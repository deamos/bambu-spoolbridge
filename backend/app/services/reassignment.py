import logging
from typing import Optional

from sqlalchemy.orm import Session

from ..models import AmsSlot, DeductionAdjustment, FilamentDeduction
from ..schemas import ReassignDeductionRequest
from .print_tracker import calculate_weight_from_length_mm, format_ams_slot_label
from .spoolman import SpoolmanClient, SpoolmanError, format_spool_display_name, normalize_hex_color

logger = logging.getLogger(__name__)


async def reassign_or_adjust_deduction(
    db: Session,
    deduction: FilamentDeduction,
    req: ReassignDeductionRequest,
    spoolman_client: SpoolmanClient,
) -> FilamentDeduction:
    """
    Retroactively reassign a print history filament deduction to a different Spoolman spool
    and/or adjust its gram measurement accurately:
      1. Refund old spool via GET + PATCH used_weight (if previously synced/adjusted).
      2. Compute accurate new grams (override_grams -> density-aware length recalc -> original grams).
      3. Charge new spool via PUT /api/v1/spool/{new_id}/use (with automatic rollback on failure!).
      4. Persist immutable DeductionAdjustment audit trail.
      5. Optionally update the live AMS slot mapping if the roll is still loaded in the printer.
    """
    old_spool_id = deduction.spoolman_spool_id
    old_grams = float(deduction.deducted_grams or 0.0)
    was_synced = deduction.status in ("synced", "adjusted") and old_spool_id is not None and old_grams > 0

    new_spool_id = req.new_spoolman_spool_id
    new_spool = await spoolman_client.get_spool(new_spool_id)
    new_fil = new_spool.get("filament") or {}
    new_density = float(new_fil.get("density") or 1.24)
    new_diameter = float(new_fil.get("diameter") or 1.75)

    recalculated_by_density = False
    if req.override_grams is not None:
        new_grams = round(float(req.override_grams), 3)
    elif req.use_density_recalculation and deduction.deducted_mm > 0 and (
        abs(new_density - deduction.density_snapshot) > 0.005
        or abs(new_diameter - deduction.diameter_snapshot) > 0.01
    ):
        new_grams = calculate_weight_from_length_mm(deduction.deducted_mm, new_density, new_diameter)
        recalculated_by_density = True
    else:
        new_grams = round(old_grams, 3)

    # Optional overflow split: if the user selected a second spool for excess weight
    overflow_spool_id = req.overflow_spoolman_spool_id
    overflow_grams = 0.0
    overflow_mm = 0.0
    overflow_spool: Optional[dict] = None
    primary_grams = new_grams

    if overflow_spool_id is not None and overflow_spool_id != new_spool_id and new_grams > 0:
        init_g = float(new_spool.get("initial_weight") or new_fil.get("weight") or 0.0)
        if new_spool.get("remaining_weight") is not None:
            avail_g = max(0.0, float(new_spool["remaining_weight"]))
        elif init_g > 0:
            avail_g = max(0.0, init_g - float(new_spool.get("used_weight") or 0.0))
        else:
            avail_g = new_grams
        if was_synced and old_spool_id == new_spool_id:
            avail_g = round(avail_g + old_grams, 3)

        if new_grams > avail_g + 0.05:
            overflow_spool = await spoolman_client.get_spool(overflow_spool_id)
            primary_grams = round(avail_g, 3)
            overflow_grams = round(max(0.0, new_grams - primary_grams), 3)
            ratio = primary_grams / new_grams if new_grams > 0 else 1.0
            overflow_mm = round(max(0.0, deduction.deducted_mm * (1.0 - ratio)), 2)

    # Execute Spoolman reconciliation with rollback protection
    if was_synced and old_spool_id == new_spool_id:
        # Same-spool weight adjustment
        delta = round(primary_grams - old_grams, 3)
        if delta > 0:
            await spoolman_client.use_weight(new_spool_id, delta)
        elif delta < 0:
            await spoolman_client.refund_weight(new_spool_id, abs(delta))
    else:
        refunded = False
        if was_synced and old_spool_id is not None:
            await spoolman_client.refund_weight(old_spool_id, old_grams)
            refunded = True

        try:
            if primary_grams > 0:
                await spoolman_client.use_weight(new_spool_id, primary_grams)
        except Exception as exc:
            # Roll back the refund on old_spool_id so Spoolman never ends up out of sync
            if refunded and old_spool_id is not None:
                try:
                    await spoolman_client.use_weight(old_spool_id, old_grams)
                except Exception as rb_exc:
                    logger.error(
                        "Rollback failed for spool #%s after reassignment error: %s",
                        old_spool_id,
                        rb_exc,
                    )
            raise SpoolmanError(f"Failed to charge Spoolman #{new_spool_id}: {exc}") from exc

    # Charge overflow spool if splitting excess
    if overflow_grams > 0 and overflow_spool_id is not None and overflow_spool is not None:
        try:
            await spoolman_client.use_weight(overflow_spool_id, overflow_grams)
        except Exception as exc:
            # Roll back primary charge if overflow charge fails
            if primary_grams > 0:
                try:
                    await spoolman_client.refund_weight(new_spool_id, primary_grams)
                except Exception:
                    pass
            if was_synced and old_spool_id is not None and old_spool_id != new_spool_id:
                try:
                    await spoolman_client.use_weight(old_spool_id, old_grams)
                except Exception:
                    pass
            raise SpoolmanError(f"Failed to charge overflow Spoolman #{overflow_spool_id}: {exc}") from exc

    # Update deduction snapshot
    deduction.spoolman_spool_id = new_spool_id
    deduction.spool_name_snapshot = format_spool_display_name(new_spool)
    deduction.color_hex_snapshot = normalize_hex_color(new_fil.get("color_hex"))
    deduction.material_snapshot = new_fil.get("material") or deduction.material_snapshot
    deduction.density_snapshot = new_density
    deduction.diameter_snapshot = new_diameter
    deduction.deducted_grams = primary_grams
    if overflow_grams > 0:
        deduction.planned_grams = primary_grams
        deduction.deducted_mm = round(max(0.0, deduction.deducted_mm - overflow_mm), 2)
    deduction.status = "adjusted" if was_synced else "synced"
    deduction.error_message = ""

    # Create split row for the overflow spool when excess was split
    if overflow_grams > 0 and overflow_spool_id is not None and overflow_spool is not None and deduction.print_job:
        ov_fil = overflow_spool.get("filament") or {}
        overflow_ded = FilamentDeduction(
            print_job_id=deduction.print_job_id,
            slot_label=deduction.slot_label,
            global_tray_id=deduction.global_tray_id,
            virtual_filament_id=deduction.virtual_filament_id,
            spoolman_spool_id=overflow_spool_id,
            spool_name_snapshot=format_spool_display_name(overflow_spool),
            color_hex_snapshot=normalize_hex_color(ov_fil.get("color_hex")),
            material_snapshot=ov_fil.get("material") or deduction.material_snapshot,
            density_snapshot=float(ov_fil.get("density") or 1.24),
            diameter_snapshot=float(ov_fil.get("diameter") or 1.75),
            planned_grams=overflow_grams,
            planned_mm=overflow_mm,
            deducted_grams=overflow_grams,
            deducted_mm=overflow_mm,
            status="synced",
            is_auto_refill_part=True,
            error_message="",
        )
        deduction.print_job.deductions.append(overflow_ded)

    # If the deduction had a generic "Tray N" fallback label, resolve it from the printer's mapped slot
    if deduction.slot_label.startswith("Tray ") and deduction.print_job:
        mapped_slot = (
            db.query(AmsSlot)
            .filter(
                AmsSlot.printer_id == deduction.print_job.printer_id,
                AmsSlot.spoolman_spool_id == new_spool_id,
            )
            .first()
        )
        if mapped_slot:
            deduction.global_tray_id = mapped_slot.global_tray_id
            deduction.slot_label = format_ams_slot_label(mapped_slot, mapped_slot.global_tray_id)

    # Record immutable audit trail
    adjustment = DeductionAdjustment(
        deduction_id=deduction.id,
        old_spool_id=old_spool_id,
        new_spool_id=new_spool_id,
        old_grams=old_grams,
        new_grams=primary_grams,
        recalculated_by_density=recalculated_by_density,
        updated_live_slot=req.also_update_live_slot,
        note=(
            f"{req.note} (split {overflow_grams:.2f}g excess to #{overflow_spool_id})".strip()
            if overflow_grams > 0 and overflow_spool_id is not None
            else (req.note or "")
        ),
    )
    db.add(adjustment)

    # Optionally sync live AMS slot so future prints use the corrected (or new overflow) spool
    live_target_spool_id = overflow_spool_id if (overflow_grams > 0 and overflow_spool_id is not None) else new_spool_id
    if req.also_update_live_slot:
        job = deduction.print_job
        slot: Optional[AmsSlot] = (
            db.query(AmsSlot)
            .filter(
                AmsSlot.printer_id == job.printer_id,
                AmsSlot.global_tray_id == deduction.global_tray_id,
            )
            .first()
        )
        if slot:
            refreshed = await spoolman_client.get_spool(live_target_spool_id)
            ref_fil = refreshed.get("filament") or {}
            init_g = float(refreshed.get("initial_weight") or ref_fil.get("weight") or 1000.0)
            rem_g = float(
                refreshed.get("remaining_weight")
                if refreshed.get("remaining_weight") is not None
                else max(0.0, init_g - float(refreshed.get("used_weight") or 0.0))
            )
            slot.spoolman_spool_id = live_target_spool_id
            slot.spoolman_spool_name = format_spool_display_name(refreshed)
            slot.spoolman_remaining_g = round(rem_g, 1)
            slot.spoolman_initial_g = round(init_g, 1)
            slot.mapping_status = "linked"
            slot.swap_reason = ""

    db.flush()
    return deduction
