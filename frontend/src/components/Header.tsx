import React from "react";
import { LayoutGrid, Layers, Link2, Plus, Wifi, WifiOff } from "lucide-react";
import type { AppSettings, Printer } from "../types";

interface HeaderProps {
  printers: Printer[];
  selectedPrinterId: number | null;
  onSelectPrinter: (id: number) => void;
  settings: AppSettings | null;
  viewMode: "grouped" | "compact";
  onChangeViewMode: (mode: "grouped" | "compact") => void;
  onOpenAddPrinter: () => void;
  showViewToggle?: boolean;
}

export const Header: React.FC<HeaderProps> = ({
  printers,
  selectedPrinterId,
  onSelectPrinter,
  settings,
  viewMode,
  onChangeViewMode,
  onOpenAddPrinter,
  showViewToggle = true,
}) => {
  const selected = printers.find((p) => p.id === selectedPrinterId) || printers[0] || null;
  const totalSlots = selected ? selected.ams_units.reduce((acc, u) => acc + u.slots.length, 0) : 0;

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-borderSubtle bg-[#0B0F14]/90 px-6 py-3.5 backdrop-blur">
      <div className="flex flex-wrap items-center gap-3">
        {printers.length > 0 ? (
          <select
            value={selected?.id ?? ""}
            onChange={(e) => onSelectPrinter(Number(e.target.value))}
            className="rounded-xl border border-borderSubtle bg-surface px-3.5 py-2 text-sm font-medium text-slate-100 outline-none focus:border-bambu"
          >
            {printers.map((p) => {
              const count = p.ams_units.reduce((acc, u) => acc + u.slots.length, 0);
              return (
                <option key={p.id} value={p.id}>
                  {p.name} · {count} Spool{count === 1 ? "" : "s"}
                </option>
              );
            })}
          </select>
        ) : (
          <span className="rounded-xl border border-borderSubtle bg-surface px-3.5 py-2 text-sm text-slate-400">
            No Printers Configured
          </span>
        )}

        {/* MQTT Status Pill */}
        {selected ? (
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
              selected.connected
                ? "border-bambu/40 bg-bambu/10 text-emerald-300"
                : "border-slate-700 bg-slate-800/70 text-slate-400"
            }`}
          >
            {selected.connected ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
            {selected.connected ? "MQTT Live" : "MQTT Offline"}
            {totalSlots > 0 ? <span className="text-slate-400">· {totalSlots} slots</span> : null}
          </span>
        ) : null}

        {/* Spoolman Status Pill */}
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
            settings?.spoolman_connected
              ? "border-bambu/30 bg-surface text-emerald-300"
              : "border-amber-500/40 bg-amber-500/10 text-amber-300"
          }`}
        >
          <Link2 className="h-3.5 w-3.5" />
          {settings?.spoolman_connected ? "Spoolman Connected" : "Spoolman Disconnected"}
        </span>
      </div>

      <div className="flex items-center gap-2.5">
        {showViewToggle ? (
          <div className="inline-flex rounded-xl border border-borderSubtle bg-surface p-0.5 text-xs">
            <button
              type="button"
              onClick={() => onChangeViewMode("compact")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-medium transition ${
                viewMode === "compact" ? "bg-surfaceElevated text-slate-100" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" />
              Compact Grid
            </button>
            <button
              type="button"
              onClick={() => onChangeViewMode("grouped")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-medium transition ${
                viewMode === "grouped" ? "bg-surfaceElevated text-slate-100" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Layers className="h-3.5 w-3.5" />
              Grouped by AMS
            </button>
          </div>
        ) : null}

        <button
          type="button"
          onClick={onOpenAddPrinter}
          className="inline-flex items-center gap-1.5 rounded-xl bg-bambu px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-bambuHover"
        >
          <Plus className="h-4 w-4" />
          Add Printer
        </button>
      </div>
    </header>
  );
};
