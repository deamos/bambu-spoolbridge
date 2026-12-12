import React from "react";
import { AlertTriangle, Link2, Radio, Wrench } from "lucide-react";
import type { AmsSlot } from "../types";
import { SpoolGraphic } from "./SpoolGraphic";

interface SlotCardProps {
  slot: AmsSlot;
  isActiveExtruding: boolean;
  compact?: boolean;
  horizontal?: boolean;
  dryingTemp?: number | null;
  onSelectSlot: (slot: AmsSlot) => void;
}

export const SlotCard: React.FC<SlotCardProps> = ({
  slot,
  isActiveExtruding,
  compact = false,
  horizontal = false,
  dryingTemp,
  onSelectSlot,
}) => {
  const isSwap = slot.mapping_status === "swap_detected";
  const isLinked = slot.mapping_status === "linked" && slot.spoolman_spool_id !== null;

  const pct =
    slot.spoolman_remaining_g !== null && slot.spoolman_initial_g && slot.spoolman_initial_g > 0
      ? Math.max(0, Math.min(100, Math.round((slot.spoolman_remaining_g / slot.spoolman_initial_g) * 100)))
      : slot.remain_percent ?? 0;

  const weightText =
    slot.spoolman_remaining_g !== null
      ? `${Math.round(slot.spoolman_remaining_g)}g`
      : slot.remain_percent !== null
      ? `${slot.remain_percent}%`
      : "—";

  const borderClasses = isSwap
    ? "border-amber-500/80 bg-amber-500/[0.06] shadow-[0_0_24px_rgba(245,158,11,0.12)]"
    : isActiveExtruding
    ? "border-bambu/80 bg-bambu/[0.06]"
    : isLinked
    ? "border-bambu/35 bg-surfaceElevated/60 hover:border-bambu/60"
    : "border-borderSubtle bg-surfaceElevated/60 hover:border-slate-600";

  const primaryTitle = isLinked && slot.spoolman_spool_name
    ? slot.spoolman_spool_name
    : slot.is_present
    ? slot.tray_sub_brands || slot.tray_type || "Loaded Spool"
    : "Empty Slot";

  if (horizontal) {
    return (
      <div
        onClick={() => onSelectSlot(slot)}
        className={`group cursor-pointer rounded-xl border p-3.5 transition-all ${borderClasses}`}
      >
        <div className="flex items-center gap-3.5">
          <div className="flex flex-col items-center gap-1">
            <span className="font-mono text-xs font-semibold text-slate-300">{slot.slot_label}</span>
            <SpoolGraphic color={slot.tray_color} size={42} dimmed={!slot.is_present} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate text-sm font-medium text-slate-100" title={primaryTitle}>
                {primaryTitle}
              </p>
              <span className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
                {slot.is_rfid ? <Radio className="h-2.5 w-2.5 text-bambu" /> : <Wrench className="h-2.5 w-2.5 text-slate-400" />}
                {slot.is_rfid ? "RFID" : "Manual"}
              </span>
            </div>
            <div className="mt-1 flex items-center gap-2 text-xs text-slate-400">
              <span className="font-mono tabular-nums">{weightText}</span>
              <span>·</span>
              <span className="truncate">
                {isLinked
                  ? `#${slot.spoolman_spool_id}${slot.tray_type ? ` · ${slot.tray_type}` : ""}`
                  : isSwap
                  ? "Swap Detected"
                  : "Unmapped"}
              </span>
              {dryingTemp ? (
                <span className="ml-auto rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                  {Math.round(dryingTemp)}°C Drying
                </span>
              ) : null}
            </div>
            <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full rounded-full transition-all"
                style={{ width: `${pct}%`, backgroundColor: slot.tray_color || "#00AE42" }}
              />
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      onClick={() => onSelectSlot(slot)}
      className={`group flex cursor-pointer flex-col justify-between rounded-xl border transition-all ${
        compact ? "p-3" : "p-3.5"
      } ${borderClasses}`}
    >
      {/* Top row: Slot label + RFID/Swap pill */}
      <div className="flex items-center justify-between gap-1.5">
        <span
          className={`font-mono text-xs font-semibold ${
            isSwap ? "text-amber-400" : isActiveExtruding ? "text-bambu" : "text-slate-300"
          }`}
        >
          {slot.slot_label}
        </span>
        {isSwap ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-300">
            <AlertTriangle className="h-2.5 w-2.5" />
            Swap
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-slate-900/70 px-1.5 py-0.5 text-[10px] font-medium text-slate-300">
            {slot.is_rfid ? "RFID" : "Manual"}
          </span>
        )}
      </div>

      {/* Center spool graphic */}
      <div className="my-2.5 flex justify-center">
        <SpoolGraphic color={slot.tray_color} size={compact ? 44 : 52} dimmed={!slot.is_present} />
      </div>

      {/* Material & progress */}
      <div className="text-center">
        <p className="truncate text-xs font-semibold text-slate-100" title={primaryTitle}>
          {primaryTitle}
        </p>
        {isLinked && slot.spoolman_spool_name && slot.tray_type ? (
          <p className="mt-0.5 truncate font-mono text-[10px] text-slate-400">
            {slot.tray_type}
          </p>
        ) : null}
        <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            className="h-full rounded-full transition-all"
            style={{ width: `${pct}%`, backgroundColor: slot.tray_color || "#00AE42" }}
          />
        </div>
      </div>

      {/* Bottom: weight + Spoolman chip or Match Spool CTA */}
      <div className="mt-2.5">
        {isSwap ? (
          <button
            type="button"
            className="w-full rounded-lg bg-amber-500 px-2 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-amber-400"
          >
            Match Spool
          </button>
        ) : (
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span className="font-mono tabular-nums text-slate-300">{weightText}</span>
            {isLinked ? (
              <span className="inline-flex items-center gap-1 rounded-md border border-bambu/35 bg-bambu/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                <Link2 className="h-2.5 w-2.5" />#{slot.spoolman_spool_id}
              </span>
            ) : (
              <span className="text-[10px] text-slate-500 group-hover:text-slate-300">Link +</span>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
