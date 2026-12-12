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

    # Execute Spoolman reconciliation with rollback protection
    if was_synced and old_spool_id == new_spool_id:
        # Same-spool weight adjustment
        delta = round(new_grams - old_grams, 3)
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
            if new_grams > 0:
                await spoolman_client.use_weight(new_spool_id, new_grams)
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

    # Update deduction snapshot
    deduction.spoolman_spool_id = new_spool_id
    deduction.spool_name_snapshot = format_spool_display_name(new_spool)
    deduction.color_hex_snapshot = normalize_hex_color(new_fil.get("color_hex"))
    deduction.material_snapshot = new_fil.get("material") or deduction.material_snapshot
    deduction.density_snapshot = new_density
    deduction.diameter_snapshot = new_diameter
    deduction.deducted_grams = new_grams
    deduction.status = "adjusted" if was_synced else "synced"
    deduction.error_message = ""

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
        new_grams=new_grams,
        recalculated_by_density=recalculated_by_density,
        updated_live_slot=req.also_update_live_slot,
        note=req.note or "",
    )
    db.add(adjustment)

    # Optionally sync live AMS slot so future prints use the corrected spool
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
            refreshed = await spoolman_client.get_spool(new_spool_id)
            ref_fil = refreshed.get("filament") or {}
            init_g = float(refreshed.get("initial_weight") or ref_fil.get("weight") or 1000.0)
            rem_g = float(
                refreshed.get("remaining_weight")
                if refreshed.get("remaining_weight") is not None
                else max(0.0, init_g - float(refreshed.get("used_weight") or 0.0))
            )
            slot.spoolman_spool_id = new_spool_id
            slot.spoolman_spool_name = format_spool_display_name(refreshed)
            slot.spoolman_remaining_g = round(rem_g, 1)
            slot.spoolman_initial_g = round(init_g, 1)
            slot.mapping_status = "linked"
            slot.swap_reason = ""

    db.flush()
    return deduction
