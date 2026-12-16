import asyncio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
from backend.app.models import AmsSlot, AmsUnit, DeductionAdjustment, Printer
from backend.app.schemas import ReassignDeductionRequest
from backend.app.services.print_tracker import (
    finalize_print_job,
    record_print_progress,
    start_or_attach_print_job,
)
from backend.app.services.reassignment import reassign_or_adjust_deduction
from backend.app.services.spoolman import SpoolmanError
from backend.app.services.threemf_parser import SliceFilamentUsage, ThreeMFMetadata


class FakeSpoolmanClient:
    """In-memory mock Spoolman client verifying PUT /use, PATCH used_weight refund, and rollback."""

    def __init__(self, spools: dict[int, dict], fail_on_use_ids: set[int] | None = None):
        self.configured = True
        self.spools = spools
        self.fail_on_use_ids = fail_on_use_ids or set()
        self.calls: list[tuple[str, int, float]] = []

    async def get_spool(self, spool_id: int) -> dict:
        return dict(self.spools[spool_id])

    async def use_weight(self, spool_id: int, grams: float) -> dict:
        if spool_id in self.fail_on_use_ids:
            raise SpoolmanError("Simulated Spoolman failure")
        self.calls.append(("use", spool_id, grams))
        sp = self.spools[spool_id]
        sp["used_weight"] = round(sp.get("used_weight", 0.0) + grams, 3)
        sp["remaining_weight"] = round(max(0.0, sp["initial_weight"] - sp["used_weight"]), 3)
        return dict(sp)

    async def refund_weight(self, spool_id: int, grams: float) -> dict:
        self.calls.append(("refund", spool_id, grams))
        sp = self.spools[spool_id]
        sp["used_weight"] = round(max(0.0, sp.get("used_weight", 0.0) - grams), 3)
        sp["remaining_weight"] = round(max(0.0, sp["initial_weight"] - sp["used_weight"]), 3)
        return dict(sp)


def _setup_printer_and_slots():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, future=True)()

    printer = Printer(
        name="X1C",
        model="X1-Carbon",
        ip_address="192.168.1.50",
        serial_number="SN_PRINT_01",
        access_code_enc="enc",
    )
    db.add(printer)
    db.flush()

    unit = AmsUnit(printer_id=printer.id, ams_id=0, unit_type="AMS 2 Pro", label="AMS 2 Pro · Unit A", slot_count=4)
    db.add(unit)
    db.flush()

    slot_a1 = AmsSlot(
        printer_id=printer.id,
        ams_unit_id=unit.id,
        ams_id=0,
        tray_id=0,
        global_tray_id=0,
        slot_label="A1",
        is_present=True,
        tray_type="PLA",
        tray_color="#111111",
        spoolman_spool_id=8,
        spoolman_spool_name="PLA Black",
        spoolman_remaining_g=500.0,
        spoolman_initial_g=1000.0,
        mapping_status="linked",
    )
    slot_a2 = AmsSlot(
        printer_id=printer.id,
        ams_unit_id=unit.id,
        ams_id=0,
        tray_id=1,
        global_tray_id=1,
        slot_label="A2",
        is_present=True,
        tray_type="PLA",
        tray_color="#111111",
        spoolman_spool_id=19,
        spoolman_spool_name="PLA Black Backup",
        spoolman_remaining_g=1000.0,
        spoolman_initial_g=1000.0,
        mapping_status="linked",
    )
    db.add_all([slot_a1, slot_a2])
    db.commit()
    return db, printer


def test_mid_print_auto_refill_splits_across_both_spools():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 500.0, "remaining_weight": 500.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        19: {"id": 19, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA Black Backup", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools)

    meta = ThreeMFMetadata(
        filename="Multiboard.3mf",
        filaments=[SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=100.0, used_mm=33500.0)],
    )
    job, runtime = start_or_attach_print_job(db, printer, "Multiboard.3mf", "T1", [0], meta, total_layers=200)

    # Printing on A1 (tray 0) up to layer 120 (60%), then AMS Auto-Refill switches to A2 (tray 1)
    record_print_progress(db, job, runtime, 40, 80, 200, 30, active_tray_id=0)
    refill = record_print_progress(db, job, runtime, 60, 120, 200, 20, active_tray_id=1)
    assert refill is True
    assert job.auto_refill_occurred is True

    asyncio.run(finalize_print_job(db, job, runtime, "completed", client, list(spools.values())))
    db.commit()

    assert len(job.deductions) == 2
    assert job.deductions[0].spoolman_spool_id == 8
    assert job.deductions[0].deducted_grams == 60.0
    assert job.deductions[1].spoolman_spool_id == 19
    assert job.deductions[1].deducted_grams == 40.0
    assert spools[8]["remaining_weight"] == 440.0
    assert spools[19]["remaining_weight"] == 960.0


def test_retroactive_reassignment_refunds_old_recalculates_density_and_updates_live_slot():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 200.0, "remaining_weight": 800.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        30: {"id": 30, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "ABS Black", "material": "ABS", "color_hex": "111111", "density": 1.04, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools)

    # Print originally deducted 50g (16750mm) from Spool #8 (PLA 1.24 g/cm3)
    meta = ThreeMFMetadata(
        filename="Bracket.3mf",
        filaments=[SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=50.0, used_mm=16750.0)],
    )
    job, runtime = start_or_attach_print_job(db, printer, "Bracket.3mf", "T2", [0], meta, total_layers=100)
    asyncio.run(finalize_print_job(db, job, runtime, "completed", client, list(spools.values())))
    db.commit()
    assert spools[8]["used_weight"] == 250.0

    # User realizes Spool #30 (ABS 1.04 g/cm3) was actually in Slot A1!
    ded = job.deductions[0]
    req = ReassignDeductionRequest(
        new_spoolman_spool_id=30,
        use_density_recalculation=True,
        also_update_live_slot=True,
        note="Swapped PLA for ABS before print",
    )
    asyncio.run(reassign_or_adjust_deduction(db, ded, req, client))
    db.commit()

    # Old spool #8 was fully refunded back to 200.0g used (800.0g remaining)
    assert spools[8]["used_weight"] == 200.0
    assert spools[8]["remaining_weight"] == 800.0
    # New spool #30 was charged density-adjusted ABS weight (~41.9g instead of 50g PLA!)
    assert 41.0 < spools[30]["used_weight"] < 43.0
    assert ded.spoolman_spool_id == 30
    assert ded.status == "adjusted"

    # Live AMS Slot A1 was also updated to Spool #30
    slot_a1 = db.query(AmsSlot).filter(AmsSlot.slot_label == "A1").first()
    assert slot_a1.spoolman_spool_id == 30

    # Audit log recorded
    adj = db.query(DeductionAdjustment).filter(DeductionAdjustment.deduction_id == ded.id).first()
    assert adj is not None
    assert adj.old_spool_id == 8
    assert adj.new_spool_id == 30
    assert adj.recalculated_by_density is True
    assert adj.updated_live_slot is True


def test_reassignment_rolls_back_refund_if_charging_new_spool_fails():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 200.0, "remaining_weight": 800.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        99: {"id": 99, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "Archived Spool", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools, fail_on_use_ids={99})

    meta = ThreeMFMetadata(
        filename="Test.3mf",
        filaments=[SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=30.0, used_mm=10000.0)],
    )
    job, runtime = start_or_attach_print_job(db, printer, "Test.3mf", "T3", [0], meta, total_layers=50)
    asyncio.run(finalize_print_job(db, job, runtime, "completed", client, list(spools.values())))
    db.commit()
    assert spools[8]["used_weight"] == 230.0

    try:
        asyncio.run(
            reassign_or_adjust_deduction(
                db,
                job.deductions[0],
                ReassignDeductionRequest(new_spoolman_spool_id=99),
                client,
            )
        )
        assert False, "Expected SpoolmanError"
    except SpoolmanError:
        pass

    # Spool #8 must remain at 230.0g used because the refund was rolled back!
    assert spools[8]["used_weight"] == 230.0


def test_overflow_on_finalize_deducts_remaining_and_holds_excess_for_prompt():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 985.0, "remaining_weight": 15.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        19: {"id": 19, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA Black Backup", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools)

    meta = ThreeMFMetadata(
        filename="BigPrint.3mf",
        filaments=[SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=40.0, used_mm=13400.0)],
    )
    job, runtime = start_or_attach_print_job(db, printer, "BigPrint.3mf", "T4", [0], meta, total_layers=100)
    asyncio.run(finalize_print_job(db, job, runtime, "completed", client, list(spools.values())))
    db.commit()

    # 15g deducted from Spool #8 (now 0g remaining), 25g held in pending_confirmation for user to pick excess spool
    assert len(job.deductions) == 2
    assert job.deductions[0].spoolman_spool_id == 8
    assert job.deductions[0].deducted_grams == 15.0
    assert job.deductions[0].status == "synced"
    assert spools[8]["remaining_weight"] == 0.0

    overflow_ded = job.deductions[1]
    assert overflow_ded.spoolman_spool_id is None
    assert overflow_ded.deducted_grams == 25.0
    assert overflow_ded.status == "pending_confirmation"
    assert overflow_ded.is_auto_refill_part is True
    assert "25.0g excess" in overflow_ded.error_message


def test_manual_reassignment_splits_excess_onto_overflow_spool():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 990.0, "remaining_weight": 10.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        19: {"id": 19, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA Black Backup", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools)

    # Start with a pending 35g deduction
    meta = ThreeMFMetadata(
        filename="SplitTest.3mf",
        filaments=[SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=35.0, used_mm=11700.0)],
    )
    job, _ = start_or_attach_print_job(db, printer, "SplitTest.3mf", "T5", [0], meta, total_layers=50)
    ded = job.deductions[0]
    ded.spoolman_spool_id = None
    ded.deducted_grams = 35.0
    ded.deducted_mm = 11700.0
    ded.status = "pending_confirmation"
    db.commit()

    req = ReassignDeductionRequest(
        new_spoolman_spool_id=8,
        overflow_spoolman_spool_id=19,
        also_update_live_slot=True,
        note="Finished roll #8 and continued on #19",
    )
    asyncio.run(reassign_or_adjust_deduction(db, ded, req, client))
    db.commit()

    assert len(job.deductions) == 2
    assert job.deductions[0].spoolman_spool_id == 8
    assert job.deductions[0].deducted_grams == 10.0
    assert job.deductions[1].spoolman_spool_id == 19
    assert job.deductions[1].deducted_grams == 25.0
    assert spools[8]["remaining_weight"] == 0.0
    assert spools[19]["remaining_weight"] == 975.0

    # Live AMS slot updated to the new overflow spool #19
    slot_a1 = db.query(AmsSlot).filter(AmsSlot.slot_label == "A1").first()
    assert slot_a1.spoolman_spool_id == 19


def test_h3c_ams_mapping2_and_color_fallback_avoid_dumping_all_filaments_to_slot_1():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, future=True)()

    printer = Printer(
        name="H3C",
        model="Bambu Lab H3C",
        connection_mode="cloud",
        ip_address="",
        serial_number="SN_H3C_01",
        access_code_enc="",
    )
    db.add(printer)
    db.flush()

    unit = AmsUnit(printer_id=printer.id, ams_id=32, unit_type="AMS", label="AMS · Unit A", slot_count=9)
    db.add(unit)
    db.flush()

    slots = [
        AmsSlot(printer_id=printer.id, ams_unit_id=unit.id, ams_id=32, tray_id=0, global_tray_id=128, slot_label="A1", is_present=True, tray_type="PLA", tray_color="#FFFFFF", spoolman_spool_id=41, spoolman_spool_name="White", mapping_status="linked"),
        AmsSlot(printer_id=printer.id, ams_unit_id=unit.id, ams_id=32, tray_id=1, global_tray_id=129, slot_label="A2", is_present=True, tray_type="PLA", tray_color="#000000", spoolman_spool_id=40, spoolman_spool_name="Black", mapping_status="linked"),
        AmsSlot(printer_id=printer.id, ams_unit_id=unit.id, ams_id=32, tray_id=3, global_tray_id=131, slot_label="A4", is_present=True, tray_type="PLA", tray_color="#DC2626", spoolman_spool_id=33, spoolman_spool_name="Red", mapping_status="linked"),
        AmsSlot(printer_id=printer.id, ams_unit_id=unit.id, ams_id=32, tray_id=4, global_tray_id=132, slot_label="A5", is_present=True, tray_type="PLA", tray_color="#F472B6", spoolman_spool_id=14, spoolman_spool_name="Pink", mapping_status="linked"),
        AmsSlot(printer_id=printer.id, ams_unit_id=unit.id, ams_id=32, tray_id=5, global_tray_id=133, slot_label="A6", is_present=True, tray_type="PLA", tray_color="#2563EB", spoolman_spool_id=45, spoolman_spool_name="Blue", mapping_status="linked"),
    ]
    db.add_all(slots)
    db.commit()

    meta = ThreeMFMetadata(
        filename="wallworm",
        filaments=[
            SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#2563EB", used_grams=6.3, used_mm=2120.0, global_tray_id=0),
            SliceFilamentUsage(virtual_id=2, material="PLA", color_hex="#F472B6", used_grams=7.3, used_mm=2460.0, global_tray_id=0),
            SliceFilamentUsage(virtual_id=3, material="PLA", color_hex="#DC2626", used_grams=5.9, used_mm=1980.0, global_tray_id=0),
            SliceFilamentUsage(virtual_id=4, material="PLA", color_hex="#000000", used_grams=0.4, used_mm=120.0, global_tray_id=0),
        ],
    )

    # Case 1: ams_mapping2 present while legacy ams_mapping is all zeros
    job1, _ = start_or_attach_print_job(
        db,
        printer,
        "wallworm",
        "T_H3C_1",
        ams_mapping=[0, 0, 0, 0],
        ams_mapping2=[
            {"ams_id": 32, "slot_id": 5},
            {"ams_id": 32, "slot_id": 4},
            {"ams_id": 32, "slot_id": 3},
            {"ams_id": 32, "slot_id": 1},
        ],
        metadata=meta,
        total_layers=138,
    )
    assert [d.spoolman_spool_id for d in job1.deductions] == [45, 14, 33, 40]
    assert [d.slot_label for d in job1.deductions] == [
        "AMS A · Slot 6",
        "AMS A · Slot 5",
        "AMS A · Slot 4",
        "AMS A · Slot 2",
    ]

    # Case 2: No ams_mapping2 and degenerate all-zero legacy/cloud tray IDs -> color+material fallback
    job2, _ = start_or_attach_print_job(
        db,
        printer,
        "wallworm",
        "T_H3C_2",
        ams_mapping=[0, 0, 0, 0],
        ams_mapping2=[],
        metadata=meta,
        total_layers=138,
    )
    assert [d.spoolman_spool_id for d in job2.deductions] == [45, 14, 33, 40]

    # Case 3: Single-color H3C print with dummy ams_mapping=[0] while actively extruding Slot 5 (global_tray_id=132)
    # Must NOT dump to Slot 1 (White #41); must resolve to Slot 5!
    printer.active_tray_id = 132
    single_meta = ThreeMFMetadata(
        filename="Master_Sword_Plate_1.3mf",
        filaments=[
            SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#F472B6", used_grams=71.5, used_mm=24000.0, global_tray_id=0),
        ],
    )
    job3, _ = start_or_attach_print_job(
        db,
        printer,
        "Master_Sword_Plate_1.3mf",
        "T_H3C_3",
        ams_mapping=[0],
        ams_mapping2=[],
        metadata=single_meta,
        total_layers=91,
    )
    assert len(job3.deductions) == 1
    assert job3.deductions[0].spoolman_spool_id == 14
    assert job3.deductions[0].global_tray_id == 132
    assert job3.deductions[0].slot_label == "AMS A · Slot 5"

    # Case 4: Single-color H3C print with unknown/fallback color (#64748B) + dummy [0] -> uses live active_tray_id (Slot 5)
    fallback_color_meta = ThreeMFMetadata(
        filename="Master_Sword_NoColor.3mf",
        filaments=[
            SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#64748B", used_grams=71.5, used_mm=24000.0, global_tray_id=0),
        ],
    )
    job4, _ = start_or_attach_print_job(
        db,
        printer,
        "Master_Sword_NoColor.3mf",
        "T_H3C_4",
        ams_mapping=[0],
        ams_mapping2=[],
        metadata=fallback_color_meta,
        total_layers=91,
    )
    assert len(job4.deductions) == 1
    assert job4.deductions[0].spoolman_spool_id == 14
    assert job4.deductions[0].global_tray_id == 132
    assert job4.deductions[0].slot_label == "AMS A · Slot 5"


def test_gcode_layer_tracking_live_and_canceled_deduction():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        19: {"id": 19, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA White", "material": "PLA", "color_hex": "FFFFFF", "density": 1.24, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools)

    # Filament 1 (Black) prints entirely on layers 1-2; Filament 2 (White) only starts on layer 3
    meta = ThreeMFMetadata(
        filename="Logo.3mf",
        filaments=[
            SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=50.0, used_mm=16700.0),
            SliceFilamentUsage(virtual_id=2, material="PLA", color_hex="#FFFFFF", used_grams=10.0, used_mm=3340.0),
        ],
        per_layer_fractions={
            1: [0.0, 0.5, 1.0, 1.0, 1.0],
            2: [0.0, 0.0, 0.0, 0.5, 1.0],
        },
    )
    job, runtime = start_or_attach_print_job(db, printer, "Logo.3mf", "T_GCODE", [0, 1], meta, total_layers=4)
    assert job.tracking_mode == "gcode_layer"

    # At layer 2 of 4: Black is 100% done (50g), White hasn't started (0g)
    record_print_progress(db, job, runtime, progress_percent=50, layer_num=2, total_layer_num=4, remaining_minutes=10, active_tray_id=0)
    assert job.tracking_mode == "gcode_layer"
    assert job.deductions[0].deducted_grams == 50.0
    assert job.deductions[1].deducted_grams == 0.0

    # Cancel at layer 2 -> Black deducts 50g, White is skipped (0g)
    asyncio.run(finalize_print_job(db, job, runtime, "canceled", client, list(spools.values())))
    db.commit()
    assert job.tracking_mode == "gcode_layer"
    assert job.deductions[0].status == "synced"
    assert job.deductions[0].deducted_grams == 50.0
    assert job.deductions[1].status == "skipped"
    assert job.deductions[1].deducted_grams == 0.0
    assert spools[8]["remaining_weight"] == 950.0
    assert spools[19]["remaining_weight"] == 1000.0


def test_active_tray_tracking_keeps_untouched_colors_at_zero():
    db, printer = _setup_printer_and_slots()
    spools = {
        8: {"id": 8, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111", "density": 1.24, "diameter": 1.75}},
        19: {"id": 19, "initial_weight": 1000.0, "used_weight": 0.0, "remaining_weight": 1000.0, "filament": {"name": "PLA White", "material": "PLA", "color_hex": "FFFFFF", "density": 1.24, "diameter": 1.75}},
    }
    client = FakeSpoolmanClient(spools)

    # No G-code per-layer curves (e.g., Cloud-only mode)
    meta = ThreeMFMetadata(
        filename="CloudLogo.3mf",
        filaments=[
            SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=60.0, used_mm=20000.0),
            SliceFilamentUsage(virtual_id=2, material="PLA", color_hex="#FFFFFF", used_grams=20.0, used_mm=6600.0),
        ],
    )
    job, runtime = start_or_attach_print_job(db, printer, "CloudLogo.3mf", "T_CLOUD", [0, 1], meta, total_layers=100)

    # Only tray 0 (Black) has been active at layer 25/100 -> 25% of 80g total = 20g goes to Black, White stays 0g
    record_print_progress(db, job, runtime, progress_percent=25, layer_num=25, total_layer_num=100, remaining_minutes=45, active_tray_id=0)
    assert job.tracking_mode == "active_tray"
    assert job.deductions[0].deducted_grams == 20.0
    assert job.deductions[1].deducted_grams == 0.0

    # Cancel right now -> Black deducts 20g, White is skipped
    asyncio.run(finalize_print_job(db, job, runtime, "canceled", client, list(spools.values())))
    db.commit()
    assert job.tracking_mode == "active_tray"
    assert job.deductions[0].deducted_grams == 20.0
    assert job.deductions[0].status == "synced"
    assert job.deductions[1].deducted_grams == 0.0
    assert job.deductions[1].status == "skipped"


def test_active_tray_tracking_is_monotonic_and_inactive_spool_never_decreases():
    db, printer = _setup_printer_and_slots()

    meta = ThreeMFMetadata(
        filename="MonotonicTest.3mf",
        filaments=[
            SliceFilamentUsage(virtual_id=1, material="PLA", color_hex="#111111", used_grams=60.0, used_mm=20000.0),
            SliceFilamentUsage(virtual_id=2, material="PLA", color_hex="#888888", used_grams=40.0, used_mm=13300.0),
        ],
    )
    job, runtime = start_or_attach_print_job(db, printer, "MonotonicTest.3mf", "T_MONO", [0, 1], meta, total_layers=100)

    # Layers 1..20 print with Black (tray 0): 20% of 100g = 20.0g credited to Black
    record_print_progress(db, job, runtime, progress_percent=20, layer_num=20, total_layer_num=100, remaining_minutes=80, active_tray_id=0)
    assert job.deductions[0].deducted_grams == 20.0
    assert job.deductions[1].deducted_grams == 0.0

    # Printer switches to Gray (tray 1) while still on layer 20 for multiple ticks:
    # Black must NOT drop even as Gray accumulates active time!
    for _ in range(5):
        record_print_progress(db, job, runtime, progress_percent=20, layer_num=20, total_layer_num=100, remaining_minutes=78, active_tray_id=1)
        assert job.deductions[0].deducted_grams == 20.0
        assert job.deductions[1].deducted_grams == 0.0

    # Layer advances to 35 while Gray (tray 1) is extruding: +15.0g goes strictly to Gray; Black stays 20.0g
    record_print_progress(db, job, runtime, progress_percent=35, layer_num=35, total_layer_num=100, remaining_minutes=65, active_tray_id=1)
    assert job.deductions[0].deducted_grams == 20.0
    assert job.deductions[1].deducted_grams == 15.0
