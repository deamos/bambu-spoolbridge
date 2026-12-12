import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowRight, Calculator, RefreshCw, X } from "lucide-react";
import { api } from "../lib/api";
import { formatUnitAndSlot, resolveDeductionSlotLabel } from "../lib/slotFormat";
import type { FilamentDeduction, Printer, SpoolmanSpool, WeightPreview } from "../types";

interface ReassignModalProps {
  deduction: FilamentDeduction;
  filename: string;
  printerId: number;
  printers: Printer[];
  onClose: () => void;
  onUpdated: () => void;
}

export const ReassignModal: React.FC<ReassignModalProps> = ({
  deduction,
  filename,
  printerId,
  printers,
  onClose,
  onUpdated,
}) => {
  const [spools, setSpools] = useState<SpoolmanSpool[]>([]);
  const [selectedSpoolId, setSelectedSpoolId] = useState<number>(deduction.spoolman_spool_id || 0);
  const [splitOverflow, setSplitOverflow] = useState(true);
  const [overflowSpoolId, setOverflowSpoolId] = useState<number>(0);
  const [preview, setPreview] = useState<WeightPreview | null>(null);
  const [useDensityRecalc, setUseDensityRecalc] = useState(true);
  const [manualOverride, setManualOverride] = useState("");
  const [alsoUpdateLiveSlot, setAlsoUpdateLiveSlot] = useState(false);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // Map each Spoolman spool ID to all AMS slots where it is currently loaded
  const { sameSlotSpoolId, sameSlotLabel, spoolLocations } = useMemo(() => {
    const locations = new Map<number, string[]>();
    const multiPrinter = printers.length > 1;
    let matchedSpoolId: number | null = null;
    let matchedSlotLabel = deduction.slot_label;

    for (const p of printers) {
      for (const unit of p.ams_units) {
        for (const slot of unit.slots) {
          const prettySlot = formatUnitAndSlot(unit, slot);
          if (slot.spoolman_spool_id) {
            const loc = multiPrinter ? `${p.name} · ${prettySlot}` : prettySlot;
            const existing = locations.get(slot.spoolman_spool_id) || [];
            if (!existing.includes(loc)) {
              existing.push(loc);
              locations.set(slot.spoolman_spool_id, existing);
            }
          }
          if (
            p.id === printerId &&
            (slot.global_tray_id === deduction.global_tray_id ||
              slot.slot_label === deduction.slot_label ||
              prettySlot === deduction.slot_label)
          ) {
            matchedSlotLabel = prettySlot;
            if (slot.spoolman_spool_id) {
              matchedSpoolId = slot.spoolman_spool_id;
            }
          }
        }
      }
    }

    const currentPrinter = printers.find((p) => p.id === printerId) || null;
    if (!matchedSlotLabel || matchedSlotLabel.startsWith("Tray ")) {
      matchedSlotLabel = resolveDeductionSlotLabel(deduction, currentPrinter);
    }

    return {
      sameSlotSpoolId: matchedSpoolId,
      sameSlotLabel: matchedSlotLabel,
      spoolLocations: locations,
    };
  }, [printers, printerId, deduction.global_tray_id, deduction.slot_label]);

  const { sameSlotSpool, otherMappedSpools, unmappedSpools } = useMemo(() => {
    let same: SpoolmanSpool | null = null;
    const mapped: SpoolmanSpool[] = [];
    const unmapped: SpoolmanSpool[] = [];

    for (const s of spools) {
      if (sameSlotSpoolId && s.id === sameSlotSpoolId) {
        same = s;
      } else if (spoolLocations.has(s.id)) {
        mapped.push(s);
      } else {
        unmapped.push(s);
      }
    }

    return {
      sameSlotSpool: same,
      otherMappedSpools: mapped,
      unmappedSpools: unmapped,
    };
  }, [spools, sameSlotSpoolId, spoolLocations]);

  const formatSpoolOption = (s: SpoolmanSpool, includeLocation = true) => {
    const locs = spoolLocations.get(s.id);
    const locTag = includeLocation && locs && locs.length > 0 ? ` [${locs.join(", ")}]` : "";
    return `#${s.id} · ${s.display_name}${locTag} (${s.material} · ${s.remaining_weight}g left)`;
  };

  useEffect(() => {
    api
      .listSpools()
      .then((list) => {
        setSpools(list);
        if (!selectedSpoolId && list.length > 0) {
          if (sameSlotSpoolId && list.some((s) => s.id === sameSlotSpoolId)) {
            setSelectedSpoolId(sameSlotSpoolId);
          } else {
            const firstMapped = list.find((s) => spoolLocations.has(s.id));
            setSelectedSpoolId(firstMapped ? firstMapped.id : list[0].id);
          }
        }
      })
      .catch((err) => setError(err.message));
  }, [sameSlotSpoolId]);

  useEffect(() => {
    if (!selectedSpoolId) return;
    api
      .previewWeight(deduction.id, selectedSpoolId)
      .then(setPreview)
      .catch(() => setPreview(null));
  }, [deduction.id, selectedSpoolId]);

  const effectiveGrams = (() => {
    const parsed = parseFloat(manualOverride);
    if (!Number.isNaN(parsed) && manualOverride.trim() !== "") return parsed;
    if (useDensityRecalc && preview?.density_changed) return preview.recalculated_grams;
    return deduction.deducted_grams;
  })();

  const selectedSpool = useMemo(
    () => spools.find((s) => s.id === selectedSpoolId) || null,
    [spools, selectedSpoolId]
  );

  // Available remaining grams on selectedSpool (adding back prior deduction if editing same synced spool)
  const selectedAvailableGrams = useMemo(() => {
    if (!selectedSpool) return null;
    const base = Math.max(0, selectedSpool.remaining_weight);
    const sameSynced =
      deduction.spoolman_spool_id === selectedSpool.id &&
      (deduction.status === "synced" || deduction.status === "adjusted");
    return sameSynced ? base + deduction.deducted_grams : base;
  }, [selectedSpool, deduction.spoolman_spool_id, deduction.status, deduction.deducted_grams]);

  const overflowExcessGrams = useMemo(() => {
    if (selectedAvailableGrams === null) return 0;
    const diff = effectiveGrams - selectedAvailableGrams;
    return diff > 0.05 ? Number(diff.toFixed(2)) : 0;
  }, [effectiveGrams, selectedAvailableGrams]);

  const overflowCandidates = useMemo(
    () =>
      spools
        .filter((s) => s.id !== selectedSpoolId)
        .sort((a, b) => {
          // Prefer spools with enough remaining weight, then mapped spools
          const aEnough = a.remaining_weight >= overflowExcessGrams ? 1 : 0;
          const bEnough = b.remaining_weight >= overflowExcessGrams ? 1 : 0;
          if (aEnough !== bEnough) return bEnough - aEnough;
          const aMapped = spoolLocations.has(a.id) ? 1 : 0;
          const bMapped = spoolLocations.has(b.id) ? 1 : 0;
          if (aMapped !== bMapped) return bMapped - aMapped;
          return b.remaining_weight - a.remaining_weight;
        }),
    [spools, selectedSpoolId, overflowExcessGrams, spoolLocations]
  );

  useEffect(() => {
    if (overflowExcessGrams > 0 && overflowCandidates.length > 0) {
      if (!overflowSpoolId || overflowSpoolId === selectedSpoolId) {
        setOverflowSpoolId(overflowCandidates[0].id);
      }
    }
  }, [overflowExcessGrams, overflowCandidates, overflowSpoolId, selectedSpoolId]);

  const willSplitOverflow =
    overflowExcessGrams > 0 &&
    splitOverflow &&
    overflowSpoolId > 0 &&
    overflowSpoolId !== selectedSpoolId;

  const primaryChargeGrams = willSplitOverflow
    ? Number(Math.max(0, selectedAvailableGrams ?? 0).toFixed(2))
    : effectiveGrams;

  const handleSubmit = async () => {
    if (!selectedSpoolId) return;
    setSaving(true);
    setError("");
    try {
      const parsedOverride =
        manualOverride.trim() !== "" && !Number.isNaN(parseFloat(manualOverride))
          ? parseFloat(manualOverride)
          : null;
      await api.reassignDeduction(deduction.id, {
        new_spoolman_spool_id: selectedSpoolId,
        overflow_spoolman_spool_id: willSplitOverflow ? overflowSpoolId : null,
        override_grams: parsedOverride,
        use_density_recalculation: useDensityRecalc,
        also_update_live_slot: alsoUpdateLiveSlot,
        note,
      });
      onUpdated();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update Spoolman inventory");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-3 backdrop-blur-sm sm:p-4">
      <div className="flex max-h-[90dvh] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-borderSubtle bg-surface shadow-2xl">
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-borderSubtle px-4 py-3 sm:px-6 sm:py-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold text-slate-100">Reassign Spool & Adjust Usage</h2>
            <p className="mt-0.5 truncate font-mono text-xs text-slate-400">
              {filename} · {sameSlotLabel}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="shrink-0 rounded-lg p-1.5 text-slate-400 hover:bg-surfaceElevated hover:text-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-6">
          {deduction.error_message ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
              <span>{deduction.error_message}</span>
            </div>
          ) : null}

          {/* Current Deduction Summary */}
          <div className="rounded-xl border border-borderSubtle bg-canvas/70 p-3.5 text-xs">
            <p className="font-semibold uppercase tracking-wider text-slate-500">Current Record</p>
            <div className="mt-1.5 flex items-center justify-between">
              <span className="flex items-center gap-2 text-slate-200">
                <span
                  className="h-2.5 w-2.5 rounded-full"
                  style={{ backgroundColor: deduction.color_hex_snapshot }}
                />
                {deduction.spoolman_spool_id ? `#${deduction.spoolman_spool_id} · ` : ""}
                {deduction.spool_name_snapshot}
              </span>
              <span className="font-mono font-semibold text-slate-100">
                -{deduction.deducted_grams.toFixed(2)}g
                {deduction.deducted_mm > 0 ? ` (${(deduction.deducted_mm / 1000).toFixed(2)}m)` : ""}
              </span>
            </div>
          </div>

          {/* Select Correct Spoolman Spool */}
          <div>
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-medium text-slate-300">Correct Spoolman Spool</label>
              {selectedSpoolId && spoolLocations.has(selectedSpoolId) ? (
                <span className="rounded-md bg-bambu/15 px-2 py-0.5 font-mono text-[10px] font-medium text-emerald-300">
                  Mapped in {spoolLocations.get(selectedSpoolId)?.join(", ")}
                </span>
              ) : null}
            </div>
            <select
              value={selectedSpoolId}
              onChange={(e) => setSelectedSpoolId(Number(e.target.value))}
              className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2.5 text-sm text-slate-100 outline-none focus:border-bambu"
            >
              {sameSlotSpool ? (
                <optgroup label={`Currently Mapped in Slot ${sameSlotLabel}`}>
                  <option value={sameSlotSpool.id}>
                    {formatSpoolOption(sameSlotSpool, true)}
                  </option>
                </optgroup>
              ) : null}
              {otherMappedSpools.length > 0 ? (
                <optgroup label="Mapped in Other AMS Slots">
                  {otherMappedSpools.map((s) => (
                    <option key={s.id} value={s.id}>
                      {formatSpoolOption(s, true)}
                    </option>
                  ))}
                </optgroup>
              ) : null}
              {unmappedSpools.length > 0 ? (
                <optgroup label={sameSlotSpool || otherMappedSpools.length > 0 ? "Other Spoolman Spools" : "Spoolman Spools"}>
                  {unmappedSpools.map((s) => (
                    <option key={s.id} value={s.id}>
                      {formatSpoolOption(s, false)}
                    </option>
                  ))}
                </optgroup>
              ) : null}
            </select>
          </div>

          {/* Overflow Prompt when selected spool doesn't have enough remaining weight */}
          {overflowExcessGrams > 0 && selectedSpool ? (
            <div className="space-y-2.5 rounded-xl border border-amber-500/40 bg-amber-500/[0.07] p-3.5 text-xs">
              <div className="flex items-center gap-2 font-semibold text-amber-300">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                Usage Exceeds Spool #{selectedSpool.id} Remaining ({(selectedAvailableGrams ?? 0).toFixed(1)}g left)
              </div>
              <p className="text-slate-300">
                This deduction ({effectiveGrams.toFixed(2)}g) overflows Spool #{selectedSpool.id} by{" "}
                <strong className="font-mono text-amber-200">{overflowExcessGrams.toFixed(2)}g</strong>.
              </p>
              {overflowCandidates.length > 0 ? (
                <>
                  <label className="flex cursor-pointer items-center gap-2 text-slate-200">
                    <input
                      type="checkbox"
                      checked={splitOverflow}
                      onChange={(e) => setSplitOverflow(e.target.checked)}
                      className="h-3.5 w-3.5 accent-bambu"
                    />
                    Split {overflowExcessGrams.toFixed(2)}g excess onto another spool
                  </label>
                  {splitOverflow ? (
                    <div>
                      <label className="block text-[11px] font-medium text-amber-200">
                        Spool for Excess ({overflowExcessGrams.toFixed(2)}g)
                      </label>
                      <select
                        value={overflowSpoolId}
                        onChange={(e) => setOverflowSpoolId(Number(e.target.value))}
                        className="mt-1 w-full rounded-xl border border-amber-500/40 bg-canvas px-3 py-2 text-xs text-slate-100 outline-none focus:border-bambu"
                      >
                        {overflowCandidates.map((s) => (
                          <option key={s.id} value={s.id}>
                            {formatSpoolOption(s, true)}
                          </option>
                        ))}
                      </select>
                    </div>
                  ) : null}
                </>
              ) : null}
            </div>
          ) : null}

          {/* Density-Aware Recalculation Preview */}
          {preview?.density_changed ? (
            <div className="rounded-xl border border-cyan-500/30 bg-cyan-500/[0.06] p-3.5 text-xs">
              <div className="flex items-center gap-2 font-semibold text-cyan-300">
                <Calculator className="h-4 w-4" />
                Material Density Difference Detected
              </div>
              <p className="mt-1 text-slate-300">
                Recalculated from extruded length ({(preview.deducted_mm / 1000).toFixed(2)}m):{" "}
                <span className="font-mono">{preview.old_density} g/cm³</span> →{" "}
                <span className="font-mono">{preview.new_density} g/cm³</span>:{" "}
                <strong className="font-mono text-cyan-200">
                  {preview.original_grams.toFixed(2)}g → {preview.recalculated_grams.toFixed(2)}g
                </strong>
              </p>
              <label className="mt-2 flex cursor-pointer items-center gap-2 text-slate-200">
                <input
                  type="checkbox"
                  checked={useDensityRecalc}
                  onChange={(e) => setUseDensityRecalc(e.target.checked)}
                  className="h-3.5 w-3.5 accent-bambu"
                />
                Use density-adjusted weight ({preview.recalculated_grams.toFixed(2)}g)
              </label>
            </div>
          ) : null}

          {/* Manual Gram Override */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-slate-300">
                Custom Weight Override (g, optional)
              </label>
              <input
                type="number"
                step="0.1"
                min="0"
                value={manualOverride}
                onChange={(e) => setManualOverride(e.target.value)}
                placeholder={effectiveGrams.toFixed(2)}
                className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 font-mono text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-bambu"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-300">Audit Note (optional)</label>
              <input
                type="text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="e.g. Swapped roll before print"
                className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-bambu"
              />
            </div>
          </div>

          {/* Live Slot Sync Option */}
          <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-borderSubtle bg-canvas/50 p-3 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={alsoUpdateLiveSlot}
              onChange={(e) => setAlsoUpdateLiveSlot(e.target.checked)}
              className="h-4 w-4 accent-bambu"
            />
            Also link live {sameSlotLabel} to this spool for future prints
          </label>

          {/* Spoolman Reconciliation Preview */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-bambu/30 bg-bambu/[0.06] px-3.5 py-2.5 text-xs">
            <span className="inline-flex items-center gap-1.5 text-slate-300">
              <RefreshCw className="h-3.5 w-3.5 text-bambu" />
              {deduction.spoolman_spool_id && deduction.status !== "pending_confirmation"
                ? `Refund +${deduction.deducted_grams.toFixed(2)}g to #${deduction.spoolman_spool_id}`
                : "Pending deduction"}
            </span>
            <ArrowRight className="h-3.5 w-3.5 text-slate-500" />
            <span className="font-mono font-semibold text-emerald-300">
              {willSplitOverflow
                ? `Deduct -${primaryChargeGrams.toFixed(2)}g from #${selectedSpoolId} + -${overflowExcessGrams.toFixed(2)}g from #${overflowSpoolId}`
                : `Deduct -${effectiveGrams.toFixed(2)}g from #${selectedSpoolId || "?"}`}
            </span>
          </div>

          {error ? (
            <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {error}
            </div>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2.5 border-t border-borderSubtle bg-canvas/60 px-4 py-3 sm:px-6 sm:py-3.5">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-borderSubtle px-4 py-2 text-xs font-medium text-slate-300 hover:bg-surfaceElevated"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={saving || !selectedSpoolId}
            onClick={handleSubmit}
            className="rounded-xl bg-bambu px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-bambuHover disabled:opacity-50"
          >
            {saving ? "Syncing Spoolman..." : "Apply & Update Spoolman"}
          </button>
        </div>
      </div>
    </div>
  );
};
