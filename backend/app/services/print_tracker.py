import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models import AmsSlot, FilamentDeduction, PrintJob, Printer, utcnow
from .color_match import color_similarity_percent, rank_spool_recommendations
from .spoolman import SpoolmanClient, format_spool_display_name, normalize_hex_color
from .threemf_parser import ThreeMFMetadata

logger = logging.getLogger(__name__)


@dataclass
class AutoRefillTransition:
    from_global_tray_id: int
    to_global_tray_id: int
    at_progress_fraction: float


@dataclass
class ActivePrintRuntime:
    job_id: int
    ams_mapping: list[int] = field(default_factory=list)
    last_active_tray: Optional[int] = None
    refill_transitions: list[AutoRefillTransition] = field(default_factory=list)
    # Tier 1: Exact per-layer cumulative fraction curves parsed from .3mf G-code
    per_layer_fractions: dict[int, list[float]] = field(default_factory=dict)
    # Tier 2: Live MQTT active tray tracking when G-code curves are unavailable
    seen_trays: set[int] = field(default_factory=set)
    tray_active_seconds: dict[int, float] = field(default_factory=dict)
    last_tick_monotonic: Optional[float] = None
    # Monotonic incremental usage credited to each deduction (keyed by deduction.id)
    deduction_used_grams: dict[int, float] = field(default_factory=dict)
    last_allocated_total_g: float = 0.0
    hydrated_from_db: bool = False


def calculate_weight_from_length_mm(length_mm: float, density: float, diameter: float = 1.75) -> float:
    """Convert extruded filament length (mm) to grams using Spoolman filament density (g/cm^3) and diameter (mm)."""
    if length_mm <= 0 or density <= 0 or diameter <= 0:
        return 0.0
    radius_mm = diameter / 2.0
    volume_mm3 = math.pi * (radius_mm ** 2) * length_mm
    volume_cm3 = volume_mm3 / 1000.0
    return round(volume_cm3 * density, 3)


def _find_slot_by_global_tray(db: Session, printer_id: int, global_tray_id: int) -> Optional[AmsSlot]:
    slot = (
        db.query(AmsSlot)
        .filter(AmsSlot.printer_id == printer_id, AmsSlot.global_tray_id == global_tray_id)
        .first()
    )
    if slot is not None:
        return slot
    # Fallback for printers whose AMS unit uses a non-zero ams_id (e.g., H3C AMS 3H uses ams_id=32)
    # when cloud amsDetailMapping / ams_mapping reports 0-based tray indices (0..8).
    if 0 <= global_tray_id < 16:
        return (
            db.query(AmsSlot)
            .filter(
                AmsSlot.printer_id == printer_id,
                AmsSlot.tray_id == global_tray_id,
                AmsSlot.ams_id < 254,
            )
            .order_by(AmsSlot.ams_id.asc())
            .first()
        )
    return None


def format_ams_slot_label(slot: Optional[AmsSlot], global_tray_id: int) -> str:
    """Format a human-readable AMS unit + slot label (e.g. 'AMS A · Slot 1', 'External Spool')."""
    if slot is not None:
        if slot.ams_id in (254, 255):
            return "External Spool"
        unit = slot.ams_unit
        unit_type = unit.unit_type if unit else "AMS"
        # Prefer the unit letter already assigned to unit.label / slot.slot_label (e.g. H3C ams_id=32 -> Unit A)
        letter = ""
        if unit and "Unit " in unit.label:
            letter = unit.label.split("Unit ", 1)[1].strip()[:1].upper()
        elif slot.slot_label and slot.slot_label[0].isalpha() and slot.slot_label != "EXT":
            letter = slot.slot_label[0].upper()
        if letter:
            return f"{unit_type} {letter} · Slot {slot.tray_id + 1}"
        if slot.ams_id >= 128:
            return f"{unit_type} · Slot {slot.tray_id + 1}"
        return f"{unit_type} · Slot {slot.tray_id + 1}"

    if global_tray_id in (254, 255):
        return "External Spool"
    if global_tray_id >= 128:
        return f"AMS HT · Slot {(global_tray_id - 128) + 1}"
    if global_tray_id >= 0:
        letter = chr(ord("A") + ((global_tray_id // 4) % 26))
        return f"AMS {letter} · Slot {(global_tray_id % 4) + 1}"
    return "External Spool"


def _find_slot_by_ams_and_tray(
    db: Session, printer_id: int, ams_id: int, tray_id: int
) -> Optional[AmsSlot]:
    return (
        db.query(AmsSlot)
        .filter(
            AmsSlot.printer_id == printer_id,
            AmsSlot.ams_id == ams_id,
            AmsSlot.tray_id == tray_id,
        )
        .first()
    )


def _find_best_slot_by_color_and_material(
    db: Session, printer_id: int, color_hex: str, material: str
) -> Optional[AmsSlot]:
    """Fallback matcher when printer/cloud reports dummy zero tray indices (e.g. H3C without ams_mapping2)."""
    slots = (
        db.query(AmsSlot)
        .filter(AmsSlot.printer_id == printer_id, AmsSlot.is_present.is_(True))
        .all()
    )
    if not slots:
        return None
    target_mat = (material or "").strip().upper()
    best_slot: Optional[AmsSlot] = None
    best_score = -1.0
    for s in slots:
        sim = color_similarity_percent(color_hex, s.tray_color)
        slot_mat = (s.tray_type or "").strip().upper()
        mat_bonus = 15.0 if (target_mat and slot_mat and (target_mat == slot_mat or target_mat in slot_mat or slot_mat in target_mat)) else 0.0
        score = sim + mat_bonus
        if score > best_score:
            best_score = score
            best_slot = s
    # Require reasonable color match (>= 70% similarity) so we don't mis-map wildly
    if best_slot and color_similarity_percent(color_hex, best_slot.tray_color) >= 70.0:
        return best_slot
    return None


def start_or_attach_print_job(
    db: Session,
    printer: Printer,
    filename: str,
    task_id: str,
    ams_mapping: list[int],
    metadata: Optional[ThreeMFMetadata],
    total_layers: int = 0,
    metadata_source: Optional[str] = None,
    ams_mapping2: Optional[list[dict[str, Any]]] = None,
) -> tuple[PrintJob, ActivePrintRuntime]:
    """Create a new PrintJob record with planned per-filament rows mapped to current AMS slots."""
    resolved_source = (
        metadata_source
        if metadata_source
        else ("3MF + MQTT" if (metadata and metadata.filaments) else "MQTT Fallback")
    )
    has_gcode_curves = bool(metadata and metadata.per_layer_fractions)
    job = PrintJob(
        printer_id=printer.id,
        task_id=task_id or "",
        filename=filename or "Untitled.3mf",
        status="printing",
        progress_percent=0,
        layer_num=0,
        total_layer_num=total_layers,
        metadata_source=resolved_source,
        tracking_mode="gcode_layer" if has_gcode_curves else "percent_estimate",
        thumbnail_base64=metadata.thumbnail_base64 if metadata else "",
    )
    db.add(job)
    db.flush()

    mapping2 = ams_mapping2 or []
    # Detect dummy all-zero legacy ams_mapping sent by H2D/H3C printers (e.g. [0, 0, 0, 0, 0, 0])
    # when multiple distinct colors are being printed.
    distinct_colors = {f.color_hex.upper() for f in (metadata.filaments if metadata else []) if f.color_hex}
    legacy_mapping_is_degenerate = (
        len(ams_mapping) > 1
        and len(set(ams_mapping)) == 1
        and ams_mapping[0] == 0
        and len(distinct_colors) > 1
    )

    if metadata and metadata.filaments:
        for idx, fil in enumerate(metadata.filaments):
            map_idx = fil.virtual_id - 1 if fil.virtual_id > 0 else idx
            slot: Optional[AmsSlot] = None
            global_tray_id: Optional[int] = None

            # Tier 1: Structured MQTT ams_mapping2 (H2D / H2C / H3C explicit {ams_id, slot_id})
            if 0 <= map_idx < len(mapping2) and isinstance(mapping2[map_idx], dict):
                m2 = mapping2[map_idx]
                raw_ams = m2.get("ams_id")
                raw_slot = m2.get("slot_id")
                if raw_ams is not None and raw_slot is not None:
                    try:
                        a_id = int(raw_ams)
                        s_id = int(raw_slot)
                        if a_id >= 0 and s_id >= 0:
                            slot = _find_slot_by_ams_and_tray(db, printer.id, a_id, s_id)
                            global_tray_id = (
                                slot.global_tray_id
                                if slot is not None
                                else (a_id if a_id in (254, 255) or a_id >= 128 else (a_id * 4) + s_id)
                            )
                    except (TypeError, ValueError):
                        pass

            # Tier 2: Cloud amsDetailMapping explicit (ams_id, slot_id)
            if slot is None and fil.ams_id is not None and fil.slot_id is not None and fil.ams_id >= 0 and fil.slot_id >= 0:
                slot = _find_slot_by_ams_and_tray(db, printer.id, fil.ams_id, fil.slot_id)
                if slot is not None:
                    global_tray_id = slot.global_tray_id
                elif global_tray_id is None:
                    global_tray_id = (
                        fil.ams_id
                        if fil.ams_id in (254, 255) or fil.ams_id >= 128
                        else (fil.ams_id * 4) + fil.slot_id
                    )

            # Tier 3: Legacy flat ams_mapping (unless degenerate all-zeros) or cloud global_tray_id
            if slot is None and not legacy_mapping_is_degenerate:
                raw_tier3_tray: Optional[int] = None
                if 0 <= map_idx < len(ams_mapping) and ams_mapping[map_idx] >= 0:
                    raw_tier3_tray = ams_mapping[map_idx]
                elif fil.global_tray_id is not None and fil.global_tray_id >= 0:
                    # Only trust fil.global_tray_id if it's not a degenerate all-zeros cloud list
                    all_cloud_zero = (
                        len(metadata.filaments) > 1
                        and len(distinct_colors) > 1
                        and all((f.global_tray_id or 0) == 0 for f in metadata.filaments)
                    )
                    if not all_cloud_zero:
                        raw_tier3_tray = fil.global_tray_id

                if raw_tier3_tray is not None:
                    candidate = _find_slot_by_global_tray(db, printer.id, raw_tier3_tray)
                    # Guard against H3C/H2D single-color dummy `0` (ams_id != 0): reject Slot 1 if
                    # the filament color doesn't match Slot 1 or the printer is actively extruding another slot.
                    reject_dummy_zero = False
                    if raw_tier3_tray == 0 and candidate is not None and candidate.ams_id != 0:
                        has_real_color = bool(fil.color_hex) and fil.color_hex.upper() != "#64748B"
                        if has_real_color and color_similarity_percent(fil.color_hex, candidate.tray_color) < 70.0:
                            reject_dummy_zero = True
                        elif (
                            len(metadata.filaments) == 1
                            and printer.active_tray_id not in (None, 255, -1)
                            and printer.active_tray_id != candidate.global_tray_id
                        ):
                            reject_dummy_zero = True

                    if not reject_dummy_zero:
                        slot = candidate
                        global_tray_id = candidate.global_tray_id if candidate is not None else raw_tier3_tray

            # Tier 4: For single-color prints, prefer the live active extruding slot if it matches (or color is unknown),
            # then fall back to color + material match against loaded AMS slots.
            if slot is None and len(metadata.filaments) == 1 and printer.active_tray_id not in (None, 255, -1):
                active_slot = _find_slot_by_global_tray(db, printer.id, printer.active_tray_id)
                if active_slot is not None and active_slot.is_present:
                    has_real_color = bool(fil.color_hex) and fil.color_hex.upper() != "#64748B"
                    if not has_real_color or color_similarity_percent(fil.color_hex, active_slot.tray_color) >= 70.0:
                        slot = active_slot
                        global_tray_id = active_slot.global_tray_id

            if slot is None and fil.color_hex:
                matched = _find_best_slot_by_color_and_material(db, printer.id, fil.color_hex, fil.material)
                if matched is not None:
                    slot = matched
                    global_tray_id = matched.global_tray_id

            if global_tray_id is None:
                global_tray_id = printer.active_tray_id if printer.active_tray_id not in (None, 255, -1) else 0
                slot = _find_slot_by_global_tray(db, printer.id, global_tray_id)
                if slot is not None:
                    global_tray_id = slot.global_tray_id

            display_slot_label = format_ams_slot_label(slot, global_tray_id)

            ded = FilamentDeduction(
                print_job_id=job.id,
                slot_label=display_slot_label,
                global_tray_id=global_tray_id,
                virtual_filament_id=fil.virtual_id,
                spoolman_spool_id=slot.spoolman_spool_id if (slot and slot.mapping_status == "linked") else None,
                spool_name_snapshot=(
                    slot.spoolman_spool_name
                    if (slot and slot.mapping_status == "linked" and slot.spoolman_spool_name)
                    else f"{fil.material} ({display_slot_label})"
                ),
                color_hex_snapshot=slot.tray_color if slot else fil.color_hex,
                material_snapshot=slot.tray_type if (slot and slot.tray_type) else fil.material,
                planned_grams=fil.used_grams,
                planned_mm=fil.used_mm,
                deducted_grams=0.0,
                deducted_mm=0.0,
                status="pending_confirmation",
            )
            db.add(ded)

    db.flush()
    runtime = ActivePrintRuntime(
        job_id=job.id,
        ams_mapping=list(ams_mapping),
        per_layer_fractions=dict(metadata.per_layer_fractions) if (metadata and metadata.per_layer_fractions) else {},
    )
    return job, runtime


def _compute_per_deduction_usage(
    job: PrintJob,
    runtime: Optional[ActivePrintRuntime],
    *,
    is_completed: bool = False,
) -> tuple[str, dict[int, tuple[float, float]]]:
    """
    Calculate per-deduction (grams, mm) using the best available tracking tier:
      1. `gcode_layer`: Exact per-layer cumulative extrusion curve parsed from .3mf G-code.
      2. `active_tray`: Live MQTT active-tray tracking (untouched trays stay at 0g; seen trays
         split estimated total usage weighted by observed active printing time).
      3. `percent_estimate`: Flat proportional scaling by overall layer/progress fraction.
    Returns (tracking_mode, {deduction.id: (grams, mm)}).
    """
    active_deds = [d for d in job.deductions if not d.is_auto_refill_part]
    if is_completed:
        mode = job.tracking_mode or (
            "gcode_layer"
            if (runtime and runtime.per_layer_fractions)
            else "percent_estimate"
        )
        return mode, {
            d.id: (round(d.planned_grams, 3), round(d.planned_mm, 2))
            for d in active_deds
        }

    overall_frac = _compute_completion_fraction(job)

    # Tier 1: Exact G-code per-layer curves
    if runtime and runtime.per_layer_fractions:
        result: dict[int, tuple[float, float]] = {}
        layer_idx = max(0, job.layer_num)
        for d in active_deds:
            curve = runtime.per_layer_fractions.get(d.virtual_filament_id)
            if curve:
                frac = curve[min(layer_idx, len(curve) - 1)]
            else:
                frac = overall_frac
            result[d.id] = (
                round(d.planned_grams * frac, 3),
                round(d.planned_mm * frac, 2),
            )
        return "gcode_layer", result

    # Tier 2: Live MQTT active-tray tracking (strictly monotonic incremental allocation)
    if runtime and runtime.seen_trays:
        seen_deds = [d for d in active_deds if d.global_tray_id in runtime.seen_trays]
        if seen_deds:
            if len(active_deds) <= 1:
                d = active_deds[0]
                return "active_tray", {
                    d.id: (
                        round(d.planned_grams * overall_frac, 3),
                        round(d.planned_mm * overall_frac, 2),
                    )
                }

            # Hydrate from persisted DB deductions once (e.g. after a mid-print restart)
            if not runtime.hydrated_from_db:
                for d in active_deds:
                    existing_g = max(0.0, min(d.planned_grams, d.deducted_grams or 0.0))
                    runtime.deduction_used_grams[d.id] = existing_g
                runtime.last_allocated_total_g = sum(runtime.deduction_used_grams.values())
                runtime.hydrated_from_db = True

            total_planned_g = sum(max(0.0, d.planned_grams) for d in active_deds)
            target_total_g = total_planned_g * overall_frac
            delta_g = max(0.0, target_total_g - runtime.last_allocated_total_g)

            if delta_g > 1e-6 and runtime.last_active_tray is not None:
                # Credit positive progress strictly to the currently extruding tray so
                # inactive trays never lose usage or move backward.
                active_targets = [
                    d
                    for d in active_deds
                    if d.global_tray_id == runtime.last_active_tray
                    and d.planned_grams > runtime.deduction_used_grams.get(d.id, 0.0) + 1e-6
                ]
                if active_targets:
                    remaining_caps = [
                        max(0.0, d.planned_grams - runtime.deduction_used_grams.get(d.id, 0.0))
                        for d in active_targets
                    ]
                    total_cap = sum(remaining_caps)
                    credited_total = 0.0
                    if total_cap > 0.0:
                        for d, cap in zip(active_targets, remaining_caps):
                            share = min(cap, delta_g * (cap / total_cap))
                            runtime.deduction_used_grams[d.id] = (
                                runtime.deduction_used_grams.get(d.id, 0.0) + share
                            )
                            credited_total += share
                    runtime.last_allocated_total_g += credited_total

            result = {}
            for d in active_deds:
                used_g = round(runtime.deduction_used_grams.get(d.id, 0.0), 3)
                ratio = (used_g / d.planned_grams) if d.planned_grams > 0 else 0.0
                used_mm = round(d.planned_mm * min(1.0, max(0.0, ratio)), 2)
                result[d.id] = (used_g, used_mm)
            return "active_tray", result

    # Tier 3: Flat percentage fallback
    return "percent_estimate", {
        d.id: (
            round(d.planned_grams * overall_frac, 3),
            round(d.planned_mm * overall_frac, 2),
        )
        for d in active_deds
    }


def record_print_progress(
    db: Session,
    job: PrintJob,
    runtime: ActivePrintRuntime,
    progress_percent: int,
    layer_num: int,
    total_layer_num: int,
    remaining_minutes: int,
    active_tray_id: Optional[int],
) -> bool:
    """
    Update live print progress and detect mid-print AMS Auto-Refill backup spool failover.
    Returns True if an Auto-Refill transition was newly detected.
    """
    job.progress_percent = max(0, min(100, progress_percent))
    if layer_num >= 0:
        job.layer_num = layer_num
    if total_layer_num > 0:
        job.total_layer_num = total_layer_num
    if remaining_minutes >= 0:
        job.remaining_minutes = remaining_minutes

    now_mono = time.monotonic()
    refill_detected = False
    if active_tray_id is not None and active_tray_id not in (255, -1):
        prev_tray = runtime.last_active_tray
        if prev_tray is not None and prev_tray != active_tray_id:
            # Check if the new tray is NOT already one of the planned trays in this job
            # (meaning it is a backup spool triggered by AMS Auto-Refill!)
            planned_trays = {d.global_tray_id for d in job.deductions if not d.is_auto_refill_part}
            if prev_tray in planned_trays and active_tray_id not in planned_trays:
                fraction = _compute_completion_fraction(job)
                runtime.refill_transitions.append(
                    AutoRefillTransition(
                        from_global_tray_id=prev_tray,
                        to_global_tray_id=active_tray_id,
                        at_progress_fraction=max(0.05, min(0.95, fraction)),
                    )
                )
                job.auto_refill_occurred = True
                refill_detected = True
                logger.info(
                    "Detected AMS Auto-Refill on job %s: tray %s -> %s at %.1f%%",
                    job.id,
                    prev_tray,
                    active_tray_id,
                    fraction * 100.0,
                )
        runtime.seen_trays.add(active_tray_id)
        dt = (
            min(60.0, max(0.0, now_mono - runtime.last_tick_monotonic))
            if runtime.last_tick_monotonic is not None
            else 1.0
        )
        runtime.tray_active_seconds[active_tray_id] = (
            runtime.tray_active_seconds.get(active_tray_id, 0.0) + max(dt, 0.1)
        )
        runtime.last_active_tray = active_tray_id
    runtime.last_tick_monotonic = now_mono

    # Update live estimated consumption for active UI display
    mode, usage_map = _compute_per_deduction_usage(job, runtime, is_completed=False)
    job.tracking_mode = mode
    for ded in job.deductions:
        if ded.status == "pending_confirmation" and ded.id in usage_map:
            used_g, used_mm = usage_map[ded.id]
            ded.deducted_grams = round(used_g, 2)
            ded.deducted_mm = round(used_mm, 1)

    return refill_detected


def _compute_completion_fraction(job: PrintJob) -> float:
    if job.status == "completed" or job.progress_percent >= 100:
        return 1.0
    if job.total_layer_num > 0 and job.layer_num > 0:
        return max(0.0, min(1.0, job.layer_num / job.total_layer_num))
    return max(0.0, min(1.0, job.progress_percent / 100.0))


async def finalize_print_job(
    db: Session,
    job: PrintJob,
    runtime: Optional[ActivePrintRuntime],
    final_status: str,
    spoolman_client: SpoolmanClient,
    spoolman_spools: list[dict[str, Any]],
    swap_policy: str = "hold",
) -> PrintJob:
    """
    Finalize a print job (completed / canceled / failed), split any mid-print Auto-Refill failover
    deductions across both spools, scale proportionally if canceled, and deduct from Spoolman
    respecting the unverified swap safety policy.
    """
    job.status = final_status
    job.finished_at = utcnow()
    if final_status == "completed":
        job.progress_percent = 100
        if job.total_layer_num > 0:
            job.layer_num = job.total_layer_num

    is_completed = final_status == "completed"
    completion_fraction = 1.0 if is_completed else _compute_completion_fraction(job)
    tracking_mode, usage_map = _compute_per_deduction_usage(job, runtime, is_completed=is_completed)
    job.tracking_mode = tracking_mode
    spools_by_id = {int(s["id"]): s for s in spoolman_spools}

    # 1. Apply mid-print Auto-Refill transitions by splitting affected deduction rows
    if runtime and runtime.refill_transitions:
        for transition in runtime.refill_transitions:
            source_ded = next(
                (
                    d
                    for d in job.deductions
                    if d.global_tray_id == transition.from_global_tray_id and not d.is_auto_refill_part
                ),
                None,
            )
            if not source_ded:
                continue

            total_g = round(source_ded.planned_grams * completion_fraction, 3)
            total_mm = round(source_ded.planned_mm * completion_fraction, 2)
            split_ratio = min(1.0, transition.at_progress_fraction / max(completion_fraction, 0.01))
            first_g = round(total_g * split_ratio, 3)
            first_mm = round(total_mm * split_ratio, 2)
            second_g = round(max(0.0, total_g - first_g), 3)
            second_mm = round(max(0.0, total_mm - first_mm), 2)

            source_ded.planned_grams = first_g
            source_ded.planned_mm = first_mm
            source_ded.deducted_grams = first_g
            source_ded.deducted_mm = first_mm

            backup_slot = _find_slot_by_global_tray(db, job.printer_id, transition.to_global_tray_id)
            backup_label = format_ams_slot_label(backup_slot, transition.to_global_tray_id)
            backup_ded = FilamentDeduction(
                print_job_id=job.id,
                slot_label=backup_label,
                global_tray_id=transition.to_global_tray_id,
                virtual_filament_id=source_ded.virtual_filament_id,
                spoolman_spool_id=(
                    backup_slot.spoolman_spool_id
                    if (backup_slot and backup_slot.mapping_status == "linked")
                    else None
                ),
                spool_name_snapshot=(
                    backup_slot.spoolman_spool_name
                    if (backup_slot and backup_slot.mapping_status == "linked" and backup_slot.spoolman_spool_name)
                    else f"{source_ded.material_snapshot} (Backup {backup_slot.slot_label if backup_slot else transition.to_global_tray_id})"
                ),
                color_hex_snapshot=backup_slot.tray_color if backup_slot else source_ded.color_hex_snapshot,
                material_snapshot=backup_slot.tray_type if (backup_slot and backup_slot.tray_type) else source_ded.material_snapshot,
                planned_grams=second_g,
                planned_mm=second_mm,
                deducted_grams=second_g,
                deducted_mm=second_mm,
                status="pending_confirmation",
                is_auto_refill_part=True,
            )
            job.deductions.append(backup_ded)
        db.flush()

    # 2. Execute Spoolman deductions for each filament row
    overflow_deductions: list[FilamentDeduction] = []
    for ded in list(job.deductions):
        if not ded.is_auto_refill_part and not (runtime and any(t.from_global_tray_id == ded.global_tray_id for t in runtime.refill_transitions)):
            if ded.id in usage_map:
                used_g, used_mm = usage_map[ded.id]
                ded.deducted_grams = round(used_g, 3)
                ded.deducted_mm = round(used_mm, 2)
            else:
                ded.deducted_grams = round(ded.planned_grams * completion_fraction, 3)
                ded.deducted_mm = round(ded.planned_mm * completion_fraction, 2)

        if ded.deducted_grams <= 0:
            ded.status = "skipped"
            continue

        slot = _find_slot_by_global_tray(db, job.printer_id, ded.global_tray_id)
        target_spool_id = ded.spoolman_spool_id

        # Guardrail: If the slot is currently flagged as swap_detected or unmapped
        if slot and slot.mapping_status != "linked":
            target_spool_id = None
            if swap_policy == "auto_match" and spoolman_spools:
                recs = rank_spool_recommendations(
                    spools=spoolman_spools,
                    detected_material=slot.tray_type or ded.material_snapshot,
                    detected_color=slot.tray_color or ded.color_hex_snapshot,
                    detected_tray_uuid=slot.tray_uuid,
                    detected_sub_brands=slot.tray_sub_brands,
                )
                if recs and recs[0].score >= 70.0:
                    target_spool_id = recs[0].spool_id
                    ded.spoolman_spool_id = target_spool_id
                    ded.spool_name_snapshot = recs[0].display_name
                    ded.color_hex_snapshot = recs[0].color_hex
                    ded.density_snapshot = recs[0].density
                    ded.diameter_snapshot = recs[0].diameter

        if target_spool_id is None:
            # Hold safely in Pending Confirmation queue!
            ded.status = "pending_confirmation"
            continue

        # Capture accurate spool density/diameter snapshot
        spool_meta = spools_by_id.get(target_spool_id)
        available_g: Optional[float] = None
        if spool_meta:
            fil = spool_meta.get("filament") or {}
            ded.spool_name_snapshot = format_spool_display_name(spool_meta)
            ded.color_hex_snapshot = normalize_hex_color(fil.get("color_hex"))
            ded.material_snapshot = fil.get("material") or ded.material_snapshot
            ded.density_snapshot = float(fil.get("density") or 1.24)
            ded.diameter_snapshot = float(fil.get("diameter") or 1.75)

            init_g = float(spool_meta.get("initial_weight") or fil.get("weight") or 0.0)
            if spool_meta.get("remaining_weight") is not None:
                available_g = max(0.0, float(spool_meta["remaining_weight"]))
            elif init_g > 0:
                available_g = max(0.0, init_g - float(spool_meta.get("used_weight") or 0.0))

        # Overflow guardrail: if usage exceeds the spool's remaining weight in Spoolman,
        # deduct what's left on the current spool and hold the excess for user spool selection.
        if spoolman_client.configured and available_g is not None and ded.deducted_grams > available_g + 0.05:
            if available_g <= 0.05:
                ded.spoolman_spool_id = None
                ded.status = "pending_confirmation"
                ded.error_message = (
                    f"Spool #{target_spool_id} has 0g remaining; select a spool for {ded.deducted_grams:.1f}g excess"
                )
                continue

            total_g = ded.deducted_grams
            total_mm = ded.deducted_mm
            primary_g = round(available_g, 3)
            excess_g = round(max(0.0, total_g - primary_g), 3)
            ratio = primary_g / total_g if total_g > 0 else 1.0
            primary_mm = round(total_mm * ratio, 2)
            excess_mm = round(max(0.0, total_mm - primary_mm), 2)

            ded.planned_grams = primary_g
            ded.planned_mm = primary_mm
            ded.deducted_grams = primary_g
            ded.deducted_mm = primary_mm

            overflow_row = FilamentDeduction(
                print_job_id=job.id,
                slot_label=ded.slot_label,
                global_tray_id=ded.global_tray_id,
                virtual_filament_id=ded.virtual_filament_id,
                spoolman_spool_id=None,
                spool_name_snapshot=f"Overflow from #{target_spool_id} ({ded.material_snapshot})",
                color_hex_snapshot=ded.color_hex_snapshot,
                material_snapshot=ded.material_snapshot,
                density_snapshot=ded.density_snapshot,
                diameter_snapshot=ded.diameter_snapshot,
                planned_grams=excess_g,
                planned_mm=excess_mm,
                deducted_grams=excess_g,
                deducted_mm=excess_mm,
                status="pending_confirmation",
                is_auto_refill_part=True,
                error_message=(
                    f"Spool #{target_spool_id} ran out ({primary_g:.1f}g remaining); "
                    f"select spool for {excess_g:.1f}g excess"
                ),
            )
            overflow_deductions.append(overflow_row)

        if spoolman_client.configured:
            try:
                updated_spool = await spoolman_client.use_weight(target_spool_id, ded.deducted_grams)
                ded.status = "synced"
                ded.error_message = ""
                rem = updated_spool.get("remaining_weight")
                if rem is not None:
                    if spool_meta is not None:
                        spool_meta["remaining_weight"] = float(rem)
                    if slot and slot.spoolman_spool_id == target_spool_id:
                        slot.spoolman_remaining_g = round(float(rem), 1)
            except Exception as exc:
                logger.error("Failed to deduct %.2fg from Spoolman #%s: %s", ded.deducted_grams, target_spool_id, exc)
                ded.status = "failed"
                ded.error_message = str(exc)[:240]
        else:
            ded.status = "pending_confirmation"
            ded.error_message = "Spoolman URL not configured"

    if overflow_deductions:
        for row in overflow_deductions:
            job.deductions.append(row)

    db.flush()
    return job
