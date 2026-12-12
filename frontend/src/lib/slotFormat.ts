import type { AmsSlot, AmsUnit, FilamentDeduction, Printer } from "../types";

export function formatUnitAndSlot(unit: AmsUnit, slot: AmsSlot): string {
  if (slot.ams_id === 254 || slot.ams_id === 255) {
    return "External Spool";
  }
  const unitType = unit.unit_type || "AMS";
  // Derive the unit letter from the already-assigned unit label / slot label so it always matches the dashboard
  // (e.g., H3C AMS 3H uses ams_id=32 which is mapped to "Unit A" / "A1..A9").
  const unitLetterMatch =
    unit.label.match(/Unit\s+([A-Z])/i) || slot.slot_label.match(/^([A-Z])\d+$/i);
  if (unitLetterMatch) {
    return `${unitType} ${unitLetterMatch[1].toUpperCase()} · Slot ${slot.tray_id + 1}`;
  }
  if (slot.ams_id >= 128) {
    return `${unitType} · Slot ${slot.tray_id + 1}`;
  }
  return `${unit.label || unitType} · Slot ${slot.tray_id + 1}`;
}

export function resolveDeductionSlotLabel(
  deduction: FilamentDeduction,
  printer?: Printer | null
): string {
  const isLegacyTray = !deduction.slot_label || deduction.slot_label.startsWith("Tray ");

  if (printer) {
    // 1. If legacy "Tray N" and assigned to a Spoolman spool, match by the mapped spool on this printer
    if (isLegacyTray && deduction.spoolman_spool_id) {
      for (const unit of printer.ams_units) {
        for (const slot of unit.slots) {
          if (slot.spoolman_spool_id === deduction.spoolman_spool_id) {
            return formatUnitAndSlot(unit, slot);
          }
        }
      }
    }

    // 2. Match by global_tray_id
    for (const unit of printer.ams_units) {
      for (const slot of unit.slots) {
        if (slot.global_tray_id === deduction.global_tray_id) {
          return formatUnitAndSlot(unit, slot);
        }
      }
    }
  }

  // 3. If already formatted (e.g. "AMS A · Slot 1" or "External Spool"), return as-is
  if (!isLegacyTray) {
    return deduction.slot_label;
  }

  // 4. Clean fallback from global_tray_id (never show raw "Tray 0")
  const tray = deduction.global_tray_id;
  if (tray === 254 || tray === 255) return "External Spool";
  if (tray >= 128) return `AMS HT · Slot ${tray - 128 + 1}`;
  if (tray >= 0) {
    const letter = String.fromCharCode(65 + (Math.floor(tray / 4) % 26));
    return `AMS ${letter} · Slot ${(tray % 4) + 1}`;
  }
  return "External Spool";
}
