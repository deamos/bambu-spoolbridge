import React from "react";
import { Activity, FileCode2, Percent } from "lucide-react";

interface TrackingModeBadgeProps {
  mode?: string;
}

export const TrackingModeBadge: React.FC<TrackingModeBadgeProps> = ({ mode }) => {
  if (mode === "gcode_layer") {
    return (
      <span
        title="Exact per-layer extrusion parsed from the sliced .3mf G-code"
        className="inline-flex items-center gap-1 rounded-md border border-bambu/40 bg-bambu/10 px-2 py-0.5 font-mono text-[10px] font-medium text-emerald-300"
      >
        <FileCode2 className="h-3 w-3 shrink-0" />
        G-code Layer
      </span>
    );
  }

  if (mode === "active_tray") {
    return (
      <span
        title="Tracked live via active AMS tray telemetry (untouched spools stay at 0g until loaded)"
        className="inline-flex items-center gap-1 rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 font-mono text-[10px] font-medium text-sky-300"
      >
        <Activity className="h-3 w-3 shrink-0" />
        Active Tray
      </span>
    );
  }

  return (
    <span
      title="Proportional estimate based on overall print progress (no .3mf G-code or live tray telemetry available)"
      className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/80 px-2 py-0.5 font-mono text-[10px] font-medium text-slate-300"
    >
      <Percent className="h-3 w-3 shrink-0" />
      % Estimate
    </span>
  );
};
