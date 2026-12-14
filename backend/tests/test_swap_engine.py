from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database import Base
from backend.app.models import AmsSlot, AmsUnit, Printer
from backend.app.services.swap_engine import resolve_active_tray_id, sync_printer_ams_telemetry


def _make_db():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, future=True)
    return Session()


def _make_printer(db):
    p = Printer(
        name="X1C Lab",
        model="X1-Carbon",
        ip_address="192.168.1.50",
        serial_number="SN_TEST_001",
        access_code_enc="enc",
    )
    db.add(p)
    db.flush()
    return p


def test_dynamic_10_spool_multi_ams_discovery_and_rfid_autolink():
    db = _make_db()
    printer = _make_printer(db)

    spools = [
        {
            "id": 14,
            "initial_weight": 1000.0,
            "remaining_weight": 742.0,
            "filament": {"name": "PLA Matte White", "material": "PLA", "color_hex": "F8FAFC", "vendor": {"name": "Bambu Lab"}},
            "extra": {"bambu_tray_uuid": '"A1000000000000000000000000000001"'},
        },
        {
            "id": 55,
            "initial_weight": 500.0,
            "remaining_weight": 460.0,
            "filament": {"name": "PA6-CF Black", "material": "PA6-CF", "color_hex": "1E293B", "vendor": {"name": "Bambu Lab"}},
            "extra": {"bambu_tray_uuid": '"C1000000000000000000000000000009"'},
        },
    ]

    # 2x 4-slot AMS 2 Pro + 1x 1-slot AMS HT + 1x External Spool = 10 slots dynamically discovered
    payload = {
        "ams": {
            "tray_exist_bits": "ff",
            "ams": [
                {
                    "id": "0",
                    "hw_ver": "AMS 2 Pro",
                    "tray": [
                        {"id": "0", "tray_uuid": "A1000000000000000000000000000001", "tray_type": "PLA", "tray_color": "F8FAFCFF", "remain": 74},
                        {"id": "1", "tray_uuid": "", "tray_type": "PETG", "tray_color": "2563EBFF", "remain": 58},
                        {"id": "2", "tray_uuid": "", "tray_type": "PLA", "tray_color": "111111FF", "remain": 30},
                        {"id": "3", "tray_uuid": "", "tray_type": "PLA", "tray_color": "334155FF", "remain": 41},
                    ],
                },
                {
                    "id": "1",
                    "hw_ver": "AMS 2 Pro",
                    "tray": [
                        {"id": "0", "tray_uuid": "", "tray_type": "PLA", "tray_color": "10B981FF", "remain": 89},
                        {"id": "1", "tray_uuid": "", "tray_type": "PLA", "tray_color": "EAB308FF", "remain": 62},
                        {"id": "2", "tray_uuid": "", "tray_type": "PLA", "tray_color": "DC2626FF", "remain": 95},
                        {"id": "3", "tray_uuid": "", "tray_type": "PETG", "tray_color": "64748BFF", "remain": 21},
                    ],
                },
                {
                    "id": "128",
                    "hw_ver": "AMS HT",
                    "dry_time": 120,
                    "dry_temp": 65,
                    "tray": [
                        {"id": "0", "tray_uuid": "C1000000000000000000000000000009", "tray_type": "PA6-CF", "tray_color": "1E293BFF", "remain": 46},
                    ],
                },
            ],
        },
        "vt_tray": {"id": "254", "tray_uuid": "", "tray_type": "TPU", "tray_color": "CBD5E1FF", "remain": 62},
    }

    sync_printer_ams_telemetry(db, printer, payload, spools)
    db.commit()

    units = db.query(AmsUnit).filter(AmsUnit.printer_id == printer.id).all()
    slots = db.query(AmsSlot).filter(AmsSlot.printer_id == printer.id).all()
    assert len(units) == 4
    assert len(slots) == 10

    a1 = db.query(AmsSlot).filter(AmsSlot.slot_label == "A1").first()
    assert a1.spoolman_spool_id == 14
    assert a1.mapping_status == "linked"

    ht = db.query(AmsSlot).filter(AmsSlot.ams_id == 128).first()
    assert ht.spoolman_spool_id == 55
    assert ht.mapping_status == "linked"


def test_swap_detection_on_unknown_rfid_and_non_rfid_changes():
    db = _make_db()
    printer = _make_printer(db)

    spools = [
        {
            "id": 8,
            "initial_weight": 1000.0,
            "remaining_weight": 310.0,
            "filament": {"name": "PLA Black", "material": "PLA", "color_hex": "111111"},
            "extra": {},
        },
        {
            "id": 14,
            "initial_weight": 1000.0,
            "remaining_weight": 742.0,
            "filament": {"name": "PLA White", "material": "PLA", "color_hex": "FFFFFF"},
            "extra": {"bambu_tray_uuid": '"A1000000000000000000000000000001"'},
        },
    ]

    initial_payload = {
        "ams": {
            "tray_exist_bits": "f",
            "ams": [
                {
                    "id": "0",
                    "tray": [
                        {"id": "0", "tray_uuid": "A1000000000000000000000000000001", "tray_type": "PLA", "tray_color": "FFFFFFFF", "remain": 74},
                        {"id": "1", "tray_uuid": "", "tray_type": "PLA", "tray_color": "111111FF", "remain": 30},
                    ],
                }
            ],
        }
    }
    sync_printer_ams_telemetry(db, printer, initial_payload, spools)

    # Manually link non-RFID slot A2 to spool #8
    a2 = db.query(AmsSlot).filter(AmsSlot.slot_label == "A2").first()
    a2.spoolman_spool_id = 8
    a2.spoolman_spool_name = "PLA Black"
    a2.spoolman_remaining_g = 310.0
    a2.mapping_status = "linked"
    db.commit()

    # Now swap A1 with an UNKNOWN RFID tag AND change A2's material/color (third-party swap)
    swapped_payload = {
        "ams": {
            "tray_exist_bits": "f",
            "ams": [
                {
                    "id": "0",
                    "tray": [
                        {"id": "0", "tray_uuid": "99999999999999999999999999999999", "tray_type": "PETG-HF", "tray_color": "F97316FF", "remain": 100},
                        {"id": "1", "tray_uuid": "", "tray_type": "PETG", "tray_color": "00FF00FF", "remain": 90},
                    ],
                }
            ],
        }
    }
    events = sync_printer_ams_telemetry(db, printer, swapped_payload, spools)
    db.commit()

    assert len(events) == 2
    a1 = db.query(AmsSlot).filter(AmsSlot.slot_label == "A1").first()
    a2 = db.query(AmsSlot).filter(AmsSlot.slot_label == "A2").first()
    assert a1.mapping_status == "swap_detected"
    assert a1.spoolman_spool_id is None
    assert a1.previous_spoolman_spool_id == 14
    assert a2.mapping_status == "swap_detected"
    assert a2.spoolman_spool_id is None
    assert a2.previous_spoolman_spool_id == 8


def test_h3c_ams_3h_zone_info_humidity_temp_and_device_extruder_snow_resolution():
    db = _make_db()
    printer = Printer(
        name="H3C Lab",
        model="Bambu Lab H3C",
        ip_address="",
        serial_number="SN_H3C_TEST_01",
        access_code_enc="",
    )
    db.add(printer)
    db.flush()

    # Exact H3C AMS 3H telemetry shape: ams_id=32, 9 slots, zone_info with humidity_raw/temp,
    # tray_now='255', and device.extruder.info[0].snow = 8199 ((32 << 8) | 7 -> A8)
    payload = {
        "ams": {
            "tray_now": "255",
            "ams": [
                {
                    "id": "32",
                    "dry_info": "1",
                    "info": "240002006",
                    "zone_info": [
                        {
                            "dry_setting": {"dry_duration": -1, "dry_filament": "", "dry_temperature": -1},
                            "dry_time": 0,
                            "humidity": "2",
                            "humidity_raw": "30",
                            "temp": "29.7",
                            "zone_id": 0,
                            "zone_slots": [5, 7],
                        },
                        {
                            "dry_setting": {"dry_duration": -1, "dry_filament": "", "dry_temperature": -1},
                            "dry_time": 0,
                            "humidity": "3",
                            "humidity_raw": "27",
                            "temp": "30.9",
                            "zone_id": 1,
                            "zone_slots": [0, 1, 2, 3, 4, 6, 8],
                        },
                    ],
                    "tray": [
                        {"id": str(i), "tray_uuid": "", "tray_type": "PLA", "tray_color": "FFFFFFFF", "remain": 80}
                        for i in range(9)
                    ],
                }
            ],
        },
        "device": {
            "extruder": {
                "state": 1,
                "info": [
                    {"id": 0, "snow": 8199, "spre": 8199, "star": 8199, "temp": 41},
                ],
            },
        },
    }

    sync_printer_ams_telemetry(db, printer, payload, [])
    db.commit()

    unit = db.query(AmsUnit).filter(AmsUnit.printer_id == printer.id, AmsUnit.ams_id == 32).first()
    assert unit is not None
    assert unit.unit_type == "AMS 3H"
    assert unit.humidity == 28  # avg(30, 27) = 28.5 -> round to 28 (banker's rounding)
    assert unit.temperature == 30.3  # avg(29.7, 30.9)

    # snow = 8199 = (32 << 8) | 7 -> resolves to slot A8 (tray_id=7, global_tray_id=135)
    active_tray = resolve_active_tray_id(db, printer.id, payload)
    slot_a8 = db.query(AmsSlot).filter(AmsSlot.printer_id == printer.id, AmsSlot.ams_id == 32, AmsSlot.tray_id == 7).first()
    assert slot_a8 is not None
    assert active_tray == slot_a8.global_tray_id

    # Delta packet with only tray_now="255" or dummy tray_now="0" (no device.extruder) on H3C must preserve existing active_tray
    assert resolve_active_tray_id(db, printer.id, {"ams": {"tray_now": "255"}}) is None
    assert resolve_active_tray_id(db, printer.id, {"ams": {"tray_now": "0"}}) is None

    # When printing from A9 (slot 8 -> snow=8200) even if legacy ams.tray_now="0", must resolve to A9 (136), NOT A1 (128)!
    slot_a9 = db.query(AmsSlot).filter(AmsSlot.printer_id == printer.id, AmsSlot.ams_id == 32, AmsSlot.tray_id == 8).first()
    assert slot_a9 is not None
    printing_a9 = {
        "ams": {"tray_now": "0"},
        "device": {"extruder": {"state": 1, "info": [{"id": 0, "snow": (32 << 8) | 8, "temp": 220}]}},
    }
    assert resolve_active_tray_id(db, printer.id, printing_a9) == slot_a9.global_tray_id

    # Unloaded snow (65280 / 0xFF00) returns 255
    unloaded_payload = {"device": {"extruder": {"state": 1, "info": [{"id": 0, "snow": 65280, "temp": 41}]}}}
    assert resolve_active_tray_id(db, printer.id, unloaded_payload) == 255


def test_x1c_tray_now_wins_over_dummy_device_extruder_snow_zero():
    db = _make_db()
    printer = _make_printer(db)

    # X1C sends BOTH a real ams.tray_now='5' (B2) AND a dummy device.extruder with snow=0, temp=16711935
    payload = {
        "ams": {
            "tray_now": "5",
            "ams": [
                {
                    "id": "0",
                    "humidity": "5",
                    "humidity_raw": "20",
                    "temp": "23.4",
                    "tray": [{"id": str(i), "tray_type": "PLA", "tray_color": "FFFFFFFF"} for i in range(4)],
                },
                {
                    "id": "1",
                    "humidity": "3",
                    "humidity_raw": "28",
                    "temp": "23.2",
                    "tray": [{"id": str(i), "tray_type": "PLA", "tray_color": "2563EBFF"} for i in range(4)],
                },
            ],
        },
        "device": {
            "extruder": {
                "state": 1,
                "info": [{"id": 0, "snow": 0, "spre": 0, "star": 0, "temp": 16711935}],
            }
        },
    }
    sync_printer_ams_telemetry(db, printer, payload, [])
    db.commit()

    # Must resolve to B2 (global_tray_id=5), NOT A1 (0)!
    assert resolve_active_tray_id(db, printer.id, payload) == 5

    # When X1C unloads (tray_now='255' + dummy snow=0/temp=16711935), must return 255, NOT A1 (0)!
    unloaded = {
        "ams": {"tray_now": "255"},
        "device": {"extruder": {"state": 1, "info": [{"id": 0, "snow": 0, "temp": 16711935}]}},
    }
    assert resolve_active_tray_id(db, printer.id, unloaded) == 255
