import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowDown, Check, Radio, Search, X } from "lucide-react";
import { api } from "../lib/api";
import type { AmsSlot, SpoolRecommendation } from "../types";
import { SpoolGraphic } from "./SpoolGraphic";

interface SwapModalProps {
  slot: AmsSlot;
  onClose: () => void;
  onLinked: () => void;
}

export const SwapModal: React.FC<SwapModalProps> = ({ slot, onClose, onLinked }) => {
  const [recommendations, setRecommendations] = useState<SpoolRecommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(slot.spoolman_spool_id);
  const [saveRfid, setSaveRfid] = useState(true);

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    api
      .getRecommendations(slot.id)
      .then((recs) => {
        if (!mounted) return;
        setRecommendations(recs);
        if (selectedId === null && recs.length > 0) {
          setSelectedId(recs[0].spool_id);
        }
      })
      .catch((err) => mounted && setError(err.message))
      .finally(() => mounted && setLoading(false));
    return () => {
      mounted = false;
    };
  }, [slot.id]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = !q
      ? recommendations
      : recommendations.filter(
          (r) =>
            r.display_name.toLowerCase().includes(q) ||
            r.material.toLowerCase().includes(q) ||
            r.vendor.toLowerCase().includes(q) ||
            String(r.spool_id).includes(q)
        );
    if (slot.spoolman_spool_id === null) return list;
    return [...list].sort((a, b) => {
      if (a.spool_id === slot.spoolman_spool_id) return -1;
      if (b.spool_id === slot.spoolman_spool_id) return 1;
      return 0;
    });
  }, [recommendations, search, slot.spoolman_spool_id]);

  const handleConfirm = async () => {
    if (selectedId === null) return;
    setSaving(true);
    setError("");
    try {
      await api.assignSlot(slot.printer_id, slot.id, selectedId, saveRfid);
      onLinked();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to link spool");
    } finally {
      setSaving(false);
    }
  };

  const handleUnlink = async () => {
    setSaving(true);
    try {
      await api.assignSlot(slot.printer_id, slot.id, null, false);
      onLinked();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to unlink slot");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-3 backdrop-blur-sm sm:p-4">
      <div className="flex max-h-[90dvh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-borderSubtle bg-surface shadow-2xl">
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-borderSubtle px-4 py-3 sm:px-6 sm:py-4">
          <div className="flex min-w-0 flex-wrap items-center gap-2 sm:gap-3">
            {slot.mapping_status === "swap_detected" ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-500/20 px-2.5 py-1 text-xs font-semibold text-amber-300">
                <AlertTriangle className="h-3.5 w-3.5" />
                SWAP DETECTED
              </span>
            ) : null}
            <h2 className="text-base font-semibold text-slate-100">
              {slot.mapping_status === "swap_detected"
                ? `Spool Change Detected — Slot ${slot.slot_label}`
                : `Map Spoolman Spool — Slot ${slot.slot_label}`}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-surfaceElevated hover:text-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Two-column body */}
        <div className="grid flex-1 grid-cols-1 gap-4 overflow-y-auto p-4 sm:gap-6 sm:p-6 md:grid-cols-12">
          {/* Left: Printer Telemetry Before -> After */}
          <div className="space-y-4 md:col-span-5">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Printer Telemetry
            </p>

            {slot.mapping_status === "linked" && slot.spoolman_spool_id !== null ? (
              <div className="rounded-xl border border-bambu/40 bg-bambu/[0.06] p-4">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                  Currently Linked Spool
                </p>
                <p className="mt-1 truncate text-sm font-semibold text-slate-100">
                  <span className="font-mono text-emerald-300">#{slot.spoolman_spool_id}</span> ·{" "}
                  {slot.spoolman_spool_name || `Spool #${slot.spoolman_spool_id}`}
                </p>
                {slot.spoolman_remaining_g !== null ? (
                  <p className="mt-1 font-mono text-xs text-slate-400">
                    {Math.round(slot.spoolman_remaining_g)}g remaining
                  </p>
                ) : null}
              </div>
            ) : null}

            {slot.previous_spool_summary ? (
              <>
                <div className="rounded-xl border border-borderSubtle bg-canvas/70 p-4 opacity-75">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Previous Spool
                  </p>
                  <p className="mt-1 text-sm text-slate-300">{slot.previous_spool_summary}</p>
                </div>
                <div className="flex justify-center text-slate-500">
                  <ArrowDown className="h-4 w-4" />
                </div>
              </>
            ) : null}

            <div className="rounded-xl border border-amber-500/40 bg-amber-500/[0.04] p-4">
              <div className="flex items-center gap-3.5">
                <SpoolGraphic color={slot.tray_color} size={56} />
                <div className="min-w-0 flex-1">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-amber-300">
                    Detected in {slot.slot_label}
                  </p>
                  <p className="mt-0.5 truncate text-sm font-semibold text-slate-100">
                    {slot.tray_sub_brands || slot.tray_type || "Loaded Filament"}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
                    <span className="rounded bg-surfaceElevated px-2 py-0.5 font-mono text-slate-300">
                      {slot.tray_type || "Unknown"}
                    </span>
                    <span className="inline-flex items-center gap-1 rounded bg-surfaceElevated px-2 py-0.5 font-mono text-slate-300">
                      <span
                        className="h-2.5 w-2.5 rounded-full"
                        style={{ backgroundColor: slot.tray_color }}
                      />
                      {slot.tray_color}
                    </span>
                  </div>
                </div>
              </div>

              {slot.is_rfid && slot.tray_uuid ? (
                <div className="mt-3 flex items-center gap-2 rounded-lg bg-canvas/80 px-3 py-2 font-mono text-xs text-emerald-300">
                  <Radio className="h-3.5 w-3.5" />
                  RFID: {slot.tray_uuid.slice(0, 8)}…{slot.tray_uuid.slice(-4)}
                </div>
              ) : (
                <p className="mt-3 text-xs text-slate-400">
                  Non-RFID / Third-Party Spool (tracked via slot telemetry & swap guards)
                </p>
              )}

              {slot.swap_reason ? (
                <p className="mt-2 text-xs text-amber-300/90">{slot.swap_reason}</p>
              ) : null}
            </div>

            {slot.is_rfid && slot.tray_uuid ? (
              <label className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-borderSubtle bg-canvas/50 p-3 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={saveRfid}
                  onChange={(e) => setSaveRfid(e.target.checked)}
                  className="h-4 w-4 accent-bambu"
                />
                Save RFID tag to Spoolman spool for instant future auto-recognition
              </label>
            ) : null}
          </div>

          {/* Right: Spoolman Inventory Picker */}
          <div className="flex flex-col md:col-span-7">
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Map to Spoolman Spool
            </p>
            <div className="relative mt-2.5">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search spools by name, brand, material, or #ID..."
                className="w-full rounded-xl border border-borderSubtle bg-canvas py-2.5 pl-9 pr-3 text-sm text-slate-100 placeholder-slate-500 outline-none focus:border-bambu"
              />
            </div>

            {error ? (
              <div className="mt-3 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {error}
              </div>
            ) : null}

            <div className="mt-3 max-h-72 flex-1 space-y-2 overflow-y-auto pr-1">
              {loading ? (
                <p className="py-8 text-center text-xs text-slate-400">Loading Spoolman inventory…</p>
              ) : filtered.length === 0 ? (
                <p className="py-8 text-center text-xs text-slate-400">
                  No matching spools found. Check your Spoolman URL in Settings or create a spool in Spoolman.
                </p>
              ) : (
                filtered.map((rec) => {
                  const active = selectedId === rec.spool_id;
                  const isCurrentlyLinked = slot.spoolman_spool_id === rec.spool_id;
                  const pct =
                    rec.initial_weight > 0
                      ? Math.max(0, Math.min(100, Math.round((rec.remaining_weight / rec.initial_weight) * 100)))
                      : 0;
                  return (
                    <button
                      key={rec.spool_id}
                      type="button"
                      onClick={() => setSelectedId(rec.spool_id)}
                      className={`flex w-full items-center gap-3 rounded-xl border p-3 text-left transition ${
                        active
                          ? "border-bambu bg-bambu/10"
                          : "border-borderSubtle bg-canvas/60 hover:border-slate-600"
                      }`}
                    >
                      <span
                        className="h-7 w-7 shrink-0 rounded-full ring-2 ring-white/10"
                        style={{ backgroundColor: rec.color_hex }}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <p className="truncate text-sm font-medium text-slate-100">
                            <span className="font-mono text-slate-400">#{rec.spool_id}</span> · {rec.display_name}
                          </p>
                          <div className="flex shrink-0 items-center gap-1.5">
                            {isCurrentlyLinked ? (
                              <span className="rounded-full border border-bambu/40 bg-bambu/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-200">
                                Currently Linked
                              </span>
                            ) : null}
                            <span className="rounded-full bg-bambu/15 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                              {rec.match_label}
                            </span>
                          </div>
                        </div>
                        <div className="mt-1.5 flex items-center gap-2">
                          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-800">
                            <div
                              className="h-full rounded-full"
                              style={{ width: `${pct}%`, backgroundColor: rec.color_hex }}
                            />
                          </div>
                          <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                            {rec.remaining_weight.toFixed(0)}g left
                          </span>
                        </div>
                      </div>
                      {active ? <Check className="h-4 w-4 shrink-0 text-bambu" /> : null}
                    </button>
                  );
                })
              )}
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2.5 border-t border-borderSubtle bg-canvas/60 px-4 py-3 sm:gap-3 sm:px-6 sm:py-3.5">
          <div>
            {slot.spoolman_spool_id !== null ? (
              <button
                type="button"
                disabled={saving}
                onClick={handleUnlink}
                className="rounded-xl border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-surfaceElevated"
              >
                Unlink Slot
              </button>
            ) : null}
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-borderSubtle px-4 py-2 text-xs font-medium text-slate-300 hover:bg-surfaceElevated"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving || selectedId === null}
              onClick={handleConfirm}
              className="rounded-xl bg-bambu px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-bambuHover disabled:opacity-50"
            >
              {saving ? "Linking..." : `Confirm & Link Slot ${slot.slot_label}`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
