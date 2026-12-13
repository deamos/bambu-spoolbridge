import React from "react";
import { Box, Flame, Layers } from "lucide-react";
import { formatUnitAndSlot, resolveDeductionSlotLabel } from "../lib/slotFormat";
import type { Printer, PrintJob } from "../types";
import { TrackingModeBadge } from "./TrackingModeBadge";

interface ActivePrintCardProps {
  printer: Printer | null;
  activeJob: PrintJob | null;
}

export const ActivePrintCard: React.FC<ActivePrintCardProps> = ({ printer, activeJob }) => {
  const pct = activeJob?.progress_percent ?? 0;
  const radius = 32;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference - (pct / 100) * circumference;

  const activeUnitAndSlot = printer?.ams_units
    .flatMap((u) => u.slots.map((s) => ({ unit: u, slot: s })))
    .find(({ slot }) => slot.global_tray_id === printer.active_tray_id);

  return (
    <div className="flex h-full flex-col rounded-2xl border border-borderSubtle bg-surface p-5">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-slate-100">Active Print Job</h2>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
            activeJob
              ? "bg-bambu/15 text-emerald-300"
              : "bg-slate-800 text-slate-400"
          }`}
        >
          {activeJob ? "Printing" : printer?.gcode_state || "Idle"}
        </span>
      </div>

      {activeJob ? (
        <>
          {/* Model Preview */}
          <div className="mt-4 flex h-40 items-center justify-center overflow-hidden rounded-xl border border-borderSubtle bg-canvas/80">
            {activeJob.thumbnail_base64 ? (
              <img
                src={activeJob.thumbnail_base64}
                alt={activeJob.filename}
                className="h-full w-full object-contain p-2"
              />
            ) : (
              <div className="flex flex-col items-center gap-2 text-slate-500">
                <Box className="h-10 w-10 text-bambu/60" />
                <span className="text-xs">3MF Preview</span>
              </div>
            )}
          </div>

          {/* Filename */}
          <p className="mt-4 truncate font-mono text-sm font-semibold text-slate-100">
            {activeJob.filename}
          </p>

          {/* Circular Progress + Layer metrics */}
          <div className="mt-4 flex items-center gap-4">
            <div className="relative flex h-20 w-20 shrink-0 items-center justify-center">
              <svg className="h-20 w-20 -rotate-90" viewBox="0 0 80 80">
                <circle cx="40" cy="40" r={radius} stroke="#262C36" strokeWidth="6" fill="none" />
                <circle
                  cx="40"
                  cy="40"
                  r={radius}
                  stroke="#00AE42"
                  strokeWidth="6"
                  strokeLinecap="round"
                  fill="none"
                  strokeDasharray={circumference}
                  strokeDashoffset={dashOffset}
                />
              </svg>
              <span className="absolute font-mono text-base font-bold text-slate-100 tabular-nums">
                {pct}%
              </span>
            </div>
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="flex items-center gap-1.5 text-sm font-medium text-slate-200">
                <Layers className="h-4 w-4 text-slate-400" />
                <span className="font-mono tabular-nums">
                  Layer {activeJob.layer_num} / {activeJob.total_layer_num || "—"}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Est. Remaining:{" "}
                <span className="font-mono text-slate-300">
                  {activeJob.remaining_minutes > 0
                    ? `${Math.floor(activeJob.remaining_minutes / 60)}h ${activeJob.remaining_minutes % 60}m`
                    : "Calculating..."}
                </span>
              </p>
              {activeUnitAndSlot ? (
                <div className="inline-flex items-center gap-1.5 rounded-full border border-bambu/40 bg-bambu/10 px-2.5 py-0.5 text-xs font-medium text-emerald-300">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: activeUnitAndSlot.slot.tray_color }}
                  />
                  Extruding from {formatUnitAndSlot(activeUnitAndSlot.unit, activeUnitAndSlot.slot)}
                </div>
              ) : null}
            </div>
          </div>

          {/* Live Multi-Spool Deductions */}
          <div className="mt-5 flex-1 border-t border-borderSubtle pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Live Multi-Spool Deductions
              </p>
              <TrackingModeBadge mode={activeJob.tracking_mode} />
            </div>
            <div className="mt-3 space-y-2">
              {activeJob.deductions.length === 0 ? (
                <p className="text-xs text-slate-500">Waiting for slicer filament telemetry…</p>
              ) : (
                activeJob.deductions.map((d) => (
                  <div key={d.id} className="flex items-center justify-between text-xs">
                    <div className="flex min-w-0 items-center gap-2">
                      <span
                        className="h-2.5 w-2.5 shrink-0 rounded-full ring-1 ring-white/20"
                        style={{ backgroundColor: d.color_hex_snapshot }}
                      />
                      <span className="font-mono text-slate-300">
                        {resolveDeductionSlotLabel(d, printer)}
                      </span>
                      <span className="truncate text-slate-400">
                        {d.spoolman_spool_id ? `Spoolman #${d.spoolman_spool_id}` : "Unmapped"}
                      </span>
                    </div>
                    <span className="shrink-0 font-mono font-medium text-slate-200 tabular-nums">
                      -{d.deducted_grams.toFixed(1)}g
                      {d.planned_grams > 0 ? (
                        <span className="text-slate-500"> / {d.planned_grams.toFixed(1)}g</span>
                      ) : null}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center py-12 text-center">
          <Box className="h-12 w-12 text-slate-700" />
          <p className="mt-3 text-sm font-medium text-slate-300">No Active Print Job</p>
          <p className="mt-1 max-w-xs text-xs text-slate-500">
            Start a print from Bambu Studio, Orca Slicer, or SD card — Bambu SpoolBridge will automatically parse the .3mf weights and track every spool.
          </p>
        </div>
      )}

      {/* Printer Temperature Footer */}
      {printer ? (
        <div className="mt-5 flex items-center justify-between rounded-xl border border-borderSubtle bg-canvas/70 px-3.5 py-2.5 font-mono text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1">
            <Flame className="h-3.5 w-3.5 text-orange-400" />
            Nozzle: <strong className="text-slate-200">{Math.round(printer.nozzle_temp)}°C</strong>
          </span>
          <span>
            Bed: <strong className="text-slate-200">{Math.round(printer.bed_temp)}°C</strong>
          </span>
          <span>
            Chamber: <strong className="text-slate-200">{Math.round(printer.chamber_temp)}°C</strong>
          </span>
        </div>
      ) : null}
    </div>
  );
};
