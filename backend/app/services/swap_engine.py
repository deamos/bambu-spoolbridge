import logging
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..models import AmsSlot, AmsUnit, Printer, SwapEvent, utcnow
from .spoolman import extract_rfid_tag, format_spool_display_name, normalize_hex_color

logger = logging.getLogger(__name__)

EMPTY_UUIDS = {"", "00000000000000000000000000000000", "FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF"}
EXTERNAL_TRAY_IDS = {254, 255}


def _is_valid_rfid(tray_uuid: Optional[str]) -> bool:
    cleaned = (tray_uuid or "").strip().upper()
    return bool(cleaned) and cleaned not in EMPTY_UUIDS


def _ams_unit_letter(ams_id: int, index_in_list: int = 0) -> str:
    if ams_id in EXTERNAL_TRAY_IDS:
        return "EXT"
    if 0 <= ams_id < 26:
        return chr(ord("A") + ams_id)
    # AMS HT units often use ams_id >= 128; map cleanly after standard units
    offset = 4 + (ams_id - 128) if ams_id >= 128 else index_in_list
    return chr(ord("A") + (offset % 26))


def _infer_unit_type(ams_id: int, slot_count: int, raw_unit: dict[str, Any]) -> str:
    if ams_id in EXTERNAL_TRAY_IDS:
        return "External"
    if ams_id >= 128 or slot_count == 1:
        return "AMS HT"
    hw_ver = str(raw_unit.get("hw_ver") or raw_unit.get("model") or "").upper()
    if "3H" in hw_ver or ams_id == 32 or slot_count > 4:
        return "AMS 3H"
    if "LITE" in hw_ver:
        return "AMS Lite"
    if "PRO" in hw_ver or "2" in hw_ver or raw_unit.get("dry_time") is not None:
        return "AMS 2 Pro"
    return "AMS"


def _parse_optional_float(raw: Any) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        val = float(s)
    except (TypeError, ValueError):
        return None
    if val < -50.0 or val > 200.0:
        return None
    return val


def _parse_optional_int(raw: Any) -> Optional[int]:
    val = _parse_optional_float(raw)
    if val is None:
        return None
    return int(round(val))


def _extract_device_ams_map(print_payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Index optional `print.device.ams` entries (used by H2D/H2C/H3C firmware) by numeric AMS unit id."""
    device = print_payload.get("device")
    if not isinstance(device, dict):
        return {}
    dev_ams = device.get("ams")
    entries: list[Any] = []
    if isinstance(dev_ams, dict):
        if isinstance(dev_ams.get("info"), list):
            entries = dev_ams["info"]
        elif isinstance(dev_ams.get("ams"), list):
            entries = dev_ams["ams"]
    elif isinstance(dev_ams, list):
        entries = dev_ams

    by_id: dict[int, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_id = entry.get("id") if entry.get("id") is not None else entry.get("ams_id")
        if raw_id is None:
            continue
        try:
            by_id[int(raw_id)] = entry
        except (TypeError, ValueError):
            continue
    return by_id


def resolve_active_tray_id(
    db: Session,
    printer_id: int,
    print_payload: dict[str, Any],
) -> Optional[int]:
    """
    Resolve the currently active/extruding global_tray_id across both classic Bambu printers
    (`print.ams.tray_now`) and newer H2D/H2C/H3C printers (`print.device.extruder.info[].snow`).
    Returns:
      - matching `AmsSlot.global_tray_id` (or `254` for External Spool) when a slot is active
      - `255` when the payload explicitly reports no active/loaded tray
      - `None` when this packet contains no authoritative active-tray fields (preserve existing state)
    """
    def _lookup_by_ams_and_slot(ams_id: int, slot_id: int) -> int:
        if ams_id in EXTERNAL_TRAY_IDS:
            return ams_id
        slot = (
            db.query(AmsSlot)
            .filter(
                AmsSlot.printer_id == printer_id,
                AmsSlot.ams_id == ams_id,
                AmsSlot.tray_id == slot_id,
            )
            .first()
        )
        if slot is not None:
            return slot.global_tray_id
        return _compute_global_tray_id(ams_id, slot_id)

    def _decode_packed_snow(raw_snow: Any) -> Optional[int]:
        try:
            snow = int(raw_snow)
        except (TypeError, ValueError):
            return None
        if snow < 0 or snow in (255, 65535, 65280):
            return 255
        if snow == 254:
            return 254
        unit_id = (snow >> 8) & 0xFF
        slot_id = snow & 0xFF
        if unit_id == 255 or slot_id == 255:
            return 255
        if unit_id == 254:
            return 254
        return _lookup_by_ams_and_slot(unit_id, slot_id)

    # 1. H2D / H2C / H3C: `print.device.extruder` (`state` + `info[].snow`)
    # Classic X1C also emits `device.extruder` with dummy `snow=0` and sentinel `temp=16711935` (0x00FF00FF);
    # skip that unpopulated sentinel so classic printers fall through cleanly to `print.ams.tray_now`.
    device = print_payload.get("device")
    if isinstance(device, dict):
        extruder = device.get("extruder")
        if isinstance(extruder, dict):
            info_list = extruder.get("info")
            if isinstance(info_list, list) and info_list:
                active_ext_id: Optional[int] = None
                raw_state = extruder.get("state")
                if raw_state is not None:
                    try:
                        active_ext_id = (int(raw_state) >> 4) & 0xF
                    except (TypeError, ValueError):
                        active_ext_id = None

                ordered = list(info_list)
                if active_ext_id is not None:
                    ordered.sort(
                        key=lambda item: 0
                        if isinstance(item, dict) and str(item.get("id")) == str(active_ext_id)
                        else 1
                    )

                saw_valid_extruder = False
                for item in ordered:
                    if not isinstance(item, dict) or "snow" not in item:
                        continue
                    # Skip X1C unpopulated device.extruder sentinel (`temp == 0x00FF00FF`)
                    if item.get("temp") == 16711935:
                        continue
                    saw_valid_extruder = True
                    decoded = _decode_packed_snow(item.get("snow"))
                    if decoded is not None and decoded != 255:
                        return decoded
                    if active_ext_id is not None and str(item.get("id")) == str(active_ext_id):
                        return 255
                if saw_valid_extruder:
                    return 255

    # 2. Classic Bambu MQTT: `print.ams.tray_now`
    # On H3C (AMS 3H, ams_id=32), legacy `ams.tray_now` reports dummy "255" or "0" while the real active
    # slot comes exclusively from `device.extruder.info[].snow`. Ignore legacy `ams.tray_now` on H3C.
    ams_data = print_payload.get("ams")
    if isinstance(ams_data, dict) and ams_data.get("tray_now") is not None:
        has_h3c_ams = (
            db.query(AmsUnit)
            .filter(AmsUnit.printer_id == printer_id, AmsUnit.ams_id == 32)
            .first()
            is not None
        )
        if has_h3c_ams:
            return None

        raw_tray = ams_data.get("tray_now")
        try:
            tray_val = int(str(raw_tray).strip())
        except (TypeError, ValueError):
            return None

        if tray_val < 0 or tray_val in (255, 65535, 65280):
            return 255
        if tray_val == 254:
            return 254
        if tray_val > 255:
            return _decode_packed_snow(tray_val)

        exact = (
            db.query(AmsSlot)
            .filter(AmsSlot.printer_id == printer_id, AmsSlot.global_tray_id == tray_val)
            .first()
        )
        if exact is not None:
            return exact.global_tray_id
        return tray_val

    return None


def _compute_global_tray_id(ams_id: int, tray_id: int) -> int:
    if ams_id in EXTERNAL_TRAY_IDS:
        return ams_id
    if ams_id >= 128:
        # AMS HT global tray indexing
        return ams_id
    return (ams_id * 4) + tray_id


def _parse_exist_bits(raw_bits: Optional[str]) -> Optional[int]:
    if raw_bits is None:
        return None
    try:
        return int(str(raw_bits), 16)
    except ValueError:
        return None


def _build_rfid_index(spools: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for spool in spools:
        if spool.get("archived"):
            continue
        tag = extract_rfid_tag(spool)
        if tag:
            index[tag] = spool
    return index


def _apply_spool_link(slot: AmsSlot, spool: dict[str, Any], status: str = "linked") -> None:
    filament = spool.get("filament") or {}
    initial_g = float(spool.get("initial_weight") or filament.get("weight") or 1000.0)
    remaining_g = float(
        spool.get("remaining_weight")
        if spool.get("remaining_weight") is not None
        else max(0.0, initial_g - float(spool.get("used_weight") or 0.0))
    )
    slot.spoolman_spool_id = int(spool["id"])
    slot.spoolman_spool_name = format_spool_display_name(spool)
    slot.spoolman_remaining_g = round(remaining_g, 1)
    slot.spoolman_initial_g = round(initial_g, 1)
    slot.mapping_status = status
    slot.swap_reason = ""


def _record_swap_detected(db: Session, slot: AmsSlot, reason: str) -> SwapEvent:
    """Safely unlink the previous spool and open a SwapEvent so the wrong spool is never deducted."""
    if slot.spoolman_spool_id is not None:
        slot.previous_spoolman_spool_id = slot.spoolman_spool_id
        rem = f" ({slot.spoolman_remaining_g:.0f}g left)" if slot.spoolman_remaining_g is not None else ""
        slot.previous_spool_summary = f"Spoolman #{slot.spoolman_spool_id} · {slot.spoolman_spool_name}{rem}"

    slot.spoolman_spool_id = None
    slot.spoolman_spool_name = ""
    slot.spoolman_remaining_g = None
    slot.spoolman_initial_g = None
    slot.mapping_status = "swap_detected"
    slot.swap_reason = reason

    # Close any prior open event on this slot to avoid duplicates
    existing_open = (
        db.query(SwapEvent)
        .filter(SwapEvent.slot_id == slot.id, SwapEvent.status == "open")
        .all()
    )
    for ev in existing_open:
        ev.status = "dismissed"
        ev.resolved_at = utcnow()

    event = SwapEvent(
        printer_id=slot.printer_id,
        slot_id=slot.id,
        slot_label=slot.slot_label,
        reason=reason,
        previous_spool_id=slot.previous_spoolman_spool_id,
        previous_spool_summary=slot.previous_spool_summary,
        detected_tray_uuid=slot.tray_uuid,
        detected_material=slot.tray_type,
        detected_color=slot.tray_color,
        status="open",
    )
    db.add(event)
    return event


def sync_printer_ams_telemetry(
    db: Session,
    printer: Printer,
    print_payload: dict[str, Any],
    spoolman_spools: list[dict[str, Any]],
) -> list[SwapEvent]:
    """
    Dynamically discover and synchronize ANY number of AMS / AMS Lite / AMS 2 Pro / AMS HT units
    and External Spools (1 to 24+ slots) from Bambu MQTT telemetry, running all swap-detection guards.
    """
    new_swap_events: list[SwapEvent] = []
    rfid_index = _build_rfid_index(spoolman_spools)
    spools_by_id = {int(s["id"]): s for s in spoolman_spools}

    ams_container = print_payload.get("ams") or {}
    ams_list = ams_container.get("ams") or []
    exist_bits = _parse_exist_bits(ams_container.get("tray_exist_bits"))
    device_ams_map = _extract_device_ams_map(print_payload)

    # 1. Process every dynamically reported AMS / AMS 2 Pro / AMS Lite / AMS HT / AMS 3H unit
    for idx, raw_unit in enumerate(ams_list):
        try:
            ams_id = int(raw_unit.get("id", idx))
        except (TypeError, ValueError):
            ams_id = idx

        trays = raw_unit.get("tray") or []
        slot_count = max(len(trays), 1)
        unit_type = _infer_unit_type(ams_id, slot_count, raw_unit)
        letter = _ams_unit_letter(ams_id, idx)
        unit_label = f"{unit_type} · Unit {letter}"

        unit = (
            db.query(AmsUnit)
            .filter(AmsUnit.printer_id == printer.id, AmsUnit.ams_id == ams_id)
            .first()
        )
        if not unit:
            unit = AmsUnit(
                printer_id=printer.id,
                ams_id=ams_id,
                unit_type=unit_type,
                label=unit_label,
                slot_count=slot_count,
            )
            db.add(unit)
            db.flush()
        else:
            unit.unit_type = unit_type
            unit.label = unit_label
            unit.slot_count = slot_count

        dev_unit = device_ams_map.get(ams_id) or {}
        zones = [z for z in (raw_unit.get("zone_info") or []) if isinstance(z, dict)]

        # Humidity: prefer raw RH% (`humidity_raw`, 1..100) when available, else discrete level (`humidity` / `humidity_idx`)
        hum_raw = _parse_optional_int(
            raw_unit.get("humidity_raw") if raw_unit.get("humidity_raw") not in (None, "") else dev_unit.get("humidity_raw")
        )
        hum_lvl = _parse_optional_int(
            raw_unit.get("humidity")
            if raw_unit.get("humidity") not in (None, "")
            else (
                raw_unit.get("humidity_idx")
                if raw_unit.get("humidity_idx") not in (None, "")
                else dev_unit.get("humidity")
            )
        )
        if hum_raw is None and hum_lvl is None and zones:
            zone_raws = [
                v
                for z in zones
                if (v := _parse_optional_int(z.get("humidity_raw"))) is not None and 1 <= v <= 100
            ]
            if zone_raws:
                hum_raw = int(round(sum(zone_raws) / len(zone_raws)))
            else:
                zone_lvls = [
                    v
                    for z in zones
                    if (v := _parse_optional_int(z.get("humidity"))) is not None and v > 0
                ]
                if zone_lvls:
                    hum_lvl = int(round(sum(zone_lvls) / len(zone_lvls)))

        if hum_raw is not None and 1 <= hum_raw <= 100:
            unit.humidity = hum_raw
        elif hum_lvl is not None and hum_lvl > 0:
            unit.humidity = hum_lvl

        # Temperature: check `temp`, `temperature`, `ams_temp` in `ams.ams[]`, `device.ams[]`, and `zone_info[]` (H3C)
        parsed_temp: Optional[float] = None
        for src in (raw_unit, dev_unit):
            for key in ("temp", "temperature", "ams_temp"):
                if key in src and src[key] not in (None, ""):
                    parsed_temp = _parse_optional_float(src[key])
                    if parsed_temp is not None:
                        break
            if parsed_temp is not None:
                break
        if parsed_temp is None and zones:
            zone_temps = [
                v
                for z in zones
                if (v := _parse_optional_float(z.get("temp"))) is not None
            ]
            if zone_temps:
                parsed_temp = round(sum(zone_temps) / len(zone_temps), 1)
        if parsed_temp is not None:
            unit.temperature = parsed_temp

        dry_time = raw_unit.get("dry_time") if raw_unit.get("dry_time") is not None else dev_unit.get("dry_time")
        if dry_time is not None and str(dry_time).strip() != "":
            parsed_dry_time = _parse_optional_int(dry_time)
            if parsed_dry_time is not None:
                unit.drying_active = parsed_dry_time > 0
        elif zones:
            zone_dry_times = [
                v
                for z in zones
                if (v := _parse_optional_int(z.get("dry_time"))) is not None
            ]
            if zone_dry_times:
                unit.drying_active = any(t > 0 for t in zone_dry_times)

        dry_temp = raw_unit.get("dry_temp") if raw_unit.get("dry_temp") is not None else dev_unit.get("dry_temp")
        if dry_temp is not None and str(dry_temp).strip() != "":
            parsed_dry_temp = _parse_optional_float(dry_temp)
            if parsed_dry_temp is not None:
                unit.drying_temp = parsed_dry_temp
        elif zones:
            zone_dry_temps = [
                v
                for z in zones
                if (
                    (_parse_optional_int(z.get("dry_time")) or 0) > 0
                    and (v := _parse_optional_float((z.get("dry_setting") or {}).get("dry_temperature"))) is not None
                    and v > 0
                )
            ]
            if zone_dry_temps:
                unit.drying_temp = max(zone_dry_temps)

        for tray_idx, raw_tray in enumerate(trays):
            try:
                tray_id = int(raw_tray.get("id", tray_idx))
            except (TypeError, ValueError):
                tray_id = tray_idx

            global_tray_id = _compute_global_tray_id(ams_id, tray_id)
            slot_label = f"{letter}{tray_id + 1}"

            # Determine presence from tray_exist_bits (if standard 0..15) or tray_type presence
            if exist_bits is not None and 0 <= global_tray_id < 16:
                is_present = bool((exist_bits >> global_tray_id) & 1)
            else:
                is_present = bool(raw_tray.get("tray_type") or raw_tray.get("tray_color"))

            ev = _sync_single_slot(
                db=db,
                printer=printer,
                unit=unit,
                ams_id=ams_id,
                tray_id=tray_id,
                global_tray_id=global_tray_id,
                slot_label=slot_label,
                raw_tray=raw_tray,
                is_present=is_present,
                rfid_index=rfid_index,
                spools_by_id=spools_by_id,
            )
            if ev:
                new_swap_events.append(ev)

    # 2. Process External Spool(s) (vt_tray, id=254, and optional dual-nozzle ext)
    vt_tray = print_payload.get("vt_tray")
    if isinstance(vt_tray, dict) and (vt_tray.get("tray_type") or vt_tray.get("tray_color") or vt_tray.get("id") is not None):
        ext_id = 254
        ext_unit = (
            db.query(AmsUnit)
            .filter(AmsUnit.printer_id == printer.id, AmsUnit.ams_id == ext_id)
            .first()
        )
        if not ext_unit:
            ext_unit = AmsUnit(
                printer_id=printer.id,
                ams_id=ext_id,
                unit_type="External",
                label="External Spool (EXT)",
                slot_count=1,
            )
            db.add(ext_unit)
            db.flush()

        is_present = bool(vt_tray.get("tray_type") or vt_tray.get("tray_color"))
        ev = _sync_single_slot(
            db=db,
            printer=printer,
            unit=ext_unit,
            ams_id=ext_id,
            tray_id=0,
            global_tray_id=ext_id,
            slot_label="EXT",
            raw_tray=vt_tray,
            is_present=is_present,
            rfid_index=rfid_index,
            spools_by_id=spools_by_id,
        )
        if ev:
            new_swap_events.append(ev)

    return new_swap_events


def _sync_single_slot(
    db: Session,
    printer: Printer,
    unit: AmsUnit,
    ams_id: int,
    tray_id: int,
    global_tray_id: int,
    slot_label: str,
    raw_tray: dict[str, Any],
    is_present: bool,
    rfid_index: dict[str, dict[str, Any]],
    spools_by_id: dict[int, dict[str, Any]],
) -> Optional[SwapEvent]:
    slot = (
        db.query(AmsSlot)
        .filter(
            AmsSlot.printer_id == printer.id,
            AmsSlot.ams_id == ams_id,
            AmsSlot.tray_id == tray_id,
        )
        .first()
    )
    is_new_slot = slot is None
    if not slot:
        slot = AmsSlot(
            printer_id=printer.id,
            ams_unit_id=unit.id,
            ams_id=ams_id,
            tray_id=tray_id,
            global_tray_id=global_tray_id,
            slot_label=slot_label,
        )
        db.add(slot)
        db.flush()

    prev_present = slot.is_present
    prev_uuid = (slot.tray_uuid or "").upper()
    prev_type = slot.tray_type or ""
    prev_color = slot.tray_color or "#64748B"
    prev_remain = slot.remain_percent

    new_uuid = (raw_tray.get("tray_uuid") or "").strip().upper()
    new_is_rfid = _is_valid_rfid(new_uuid)
    new_type = (raw_tray.get("tray_type") or "").strip()
    new_sub = (raw_tray.get("tray_sub_brands") or "").strip()
    new_color = normalize_hex_color(raw_tray.get("tray_color")) if raw_tray.get("tray_color") else prev_color
    raw_remain = raw_tray.get("remain")
    new_remain = int(raw_remain) if raw_remain is not None and int(raw_remain) >= 0 else None

    slot.global_tray_id = global_tray_id
    slot.slot_label = slot_label
    slot.is_present = is_present
    slot.is_rfid = new_is_rfid
    slot.tray_uuid = new_uuid if new_is_rfid else ""
    slot.tray_type = new_type
    slot.tray_sub_brands = new_sub
    slot.tray_color = new_color
    slot.remain_percent = new_remain
    if raw_tray.get("nozzle_temp_min") is not None:
        slot.nozzle_temp_min = int(raw_tray["nozzle_temp_min"])
    if raw_tray.get("nozzle_temp_max") is not None:
        slot.nozzle_temp_max = int(raw_tray["nozzle_temp_max"])

    # If spool was physically removed from slot
    if not is_present:
        if prev_present and slot.spoolman_spool_id is not None:
            rem = f" ({slot.spoolman_remaining_g:.0f}g left)" if slot.spoolman_remaining_g is not None else ""
            slot.previous_spoolman_spool_id = slot.spoolman_spool_id
            slot.previous_spool_summary = f"Spoolman #{slot.spoolman_spool_id} · {slot.spoolman_spool_name}{rem}"
            slot.spoolman_spool_id = None
            slot.spoolman_spool_name = ""
            slot.spoolman_remaining_g = None
            slot.spoolman_initial_g = None
            slot.mapping_status = "unmapped"
            slot.swap_reason = ""
        return None

    # --- LAYER 1: Official Bambu RFID Auto-Recognition ---
    if new_is_rfid:
        matched_spool = rfid_index.get(new_uuid)
        if matched_spool:
            _apply_spool_link(slot, matched_spool, status="linked")
            # Resolve any open swap events on this slot automatically
            for ev in db.query(SwapEvent).filter(SwapEvent.slot_id == slot.id, SwapEvent.status == "open").all():
                ev.status = "resolved"
                ev.resolved_spool_id = int(matched_spool["id"])
                ev.resolved_at = utcnow()
            return None

        # Unrecognized RFID tag appeared in a slot that held a different spool or UUID
        if not is_new_slot and (
            (prev_uuid and prev_uuid != new_uuid)
            or (not prev_present and slot.previous_spoolman_spool_id is not None)
            or (slot.spoolman_spool_id is not None)
        ):
            return _record_swap_detected(
                db,
                slot,
                f"New Bambu RFID tag ({new_uuid[:8]}...) detected in {slot_label}",
            )
        if slot.spoolman_spool_id is None and slot.mapping_status != "swap_detected":
            slot.mapping_status = "unmapped"
        return None

    # --- LAYER 2: Non-RFID / Third-Party Spool Change Detection ---
    if not is_new_slot:
        # Signal A: Physical removal & re-insertion (tray_exist_bits 0 -> 1)
        if not prev_present and is_present and (slot.previous_spoolman_spool_id is not None or slot.spoolman_spool_id is not None):
            return _record_swap_detected(
                db,
                slot,
                f"Spool physically reinserted into {slot_label} (non-RFID)",
            )

        # Signal B: Material or Color profile changed on the printer/slicer
        if slot.spoolman_spool_id is not None:
            material_changed = bool(prev_type and new_type and prev_type.upper() != new_type.upper())
            color_changed = bool(prev_color and new_color and prev_color.upper() != new_color.upper())
            if material_changed or color_changed:
                diff_parts = []
                if material_changed:
                    diff_parts.append(f"material {prev_type} → {new_type}")
                if color_changed:
                    diff_parts.append(f"color {prev_color} → {new_color}")
                return _record_swap_detected(
                    db,
                    slot,
                    f"Slot profile changed ({', '.join(diff_parts)})",
                )

            # Signal C: Significant upward jump in AMS remaining percentage (+20% or more)
            if prev_remain is not None and new_remain is not None and (new_remain - prev_remain) >= 20:
                return _record_swap_detected(
                    db,
                    slot,
                    f"Remaining estimate jumped {prev_remain}% → {new_remain}% (possible fresh roll)",
                )

    # Refresh cached remaining grams from Spoolman if linked
    if slot.spoolman_spool_id is not None and slot.spoolman_spool_id in spools_by_id:
        _apply_spool_link(slot, spools_by_id[slot.spoolman_spool_id], status="linked")

    return None
