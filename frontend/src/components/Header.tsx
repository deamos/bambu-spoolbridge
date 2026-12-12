import React from "react";
import { LayoutGrid, Layers, Link2, Menu, Plus, Wifi, WifiOff } from "lucide-react";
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
  onOpenMobileNav?: () => void;
  mobileAlertCount?: number;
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
  onOpenMobileNav,
  mobileAlertCount = 0,
}) => {
  const selected = printers.find((p) => p.id === selectedPrinterId) || printers[0] || null;
  const totalSlots = selected ? selected.ams_units.reduce((acc, u) => acc + u.slots.length, 0) : 0;

  return (
    <header className="flex flex-wrap items-center justify-between gap-2.5 border-b border-borderSubtle bg-[#0B0F14]/90 px-3.5 py-2.5 backdrop-blur sm:gap-3 sm:px-6 sm:py-3.5">
      <div className="flex min-w-0 flex-wrap items-center gap-2 sm:gap-3">
        {onOpenMobileNav ? (
          <button
            type="button"
            onClick={onOpenMobileNav}
            aria-label="Open navigation menu"
            className="relative inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-borderSubtle bg-surface text-slate-200 hover:bg-surfaceElevated lg:hidden"
          >
            <Menu className="h-5 w-5" />
            {mobileAlertCount > 0 ? (
              <span className="absolute -right-1 -top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-amber-500 px-1 font-mono text-[10px] font-bold text-slate-950">
                {mobileAlertCount}
              </span>
            ) : null}
          </button>
        ) : null}

        {printers.length > 0 ? (
          <select
            value={selected?.id ?? ""}
            onChange={(e) => onSelectPrinter(Number(e.target.value))}
            className="max-w-[200px] truncate rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-sm font-medium text-slate-100 outline-none focus:border-bambu sm:max-w-none sm:px-3.5"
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
          <span className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs text-slate-400 sm:px-3.5 sm:text-sm">
            No Printers Configured
          </span>
        )}

        {/* MQTT Status Pill */}
        {selected ? (
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium sm:px-3 sm:text-xs ${
              selected.connected
                ? "border-bambu/40 bg-bambu/10 text-emerald-300"
                : "border-slate-700 bg-slate-800/70 text-slate-400"
            }`}
          >
            {selected.connected ? <Wifi className="h-3.5 w-3.5 shrink-0" /> : <WifiOff className="h-3.5 w-3.5 shrink-0" />}
            <span>{selected.connected ? "MQTT Live" : "MQTT Offline"}</span>
            {totalSlots > 0 ? <span className="hidden text-slate-400 sm:inline">· {totalSlots} slots</span> : null}
          </span>
        ) : null}

        {/* Spoolman Status Pill */}
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium sm:px-3 sm:text-xs ${
            settings?.spoolman_connected
              ? "border-bambu/30 bg-surface text-emerald-300"
              : "border-amber-500/40 bg-amber-500/10 text-amber-300"
          }`}
        >
          <Link2 className="h-3.5 w-3.5 shrink-0" />
          <span className="sm:hidden">{settings?.spoolman_connected ? "Spoolman" : "No Spoolman"}</span>
          <span className="hidden sm:inline">
            {settings?.spoolman_connected ? "Spoolman Connected" : "Spoolman Disconnected"}
          </span>
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
        {showViewToggle ? (
          <div className="inline-flex rounded-xl border border-borderSubtle bg-surface p-0.5 text-xs">
            <button
              type="button"
              onClick={() => onChangeViewMode("compact")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 font-medium transition sm:px-2.5 ${
                viewMode === "compact" ? "bg-surfaceElevated text-slate-100" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Compact Grid</span>
              <span className="sm:hidden">Compact</span>
            </button>
            <button
              type="button"
              onClick={() => onChangeViewMode("grouped")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 font-medium transition sm:px-2.5 ${
                viewMode === "grouped" ? "bg-surfaceElevated text-slate-100" : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Layers className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Grouped by AMS</span>
              <span className="sm:hidden">Grouped</span>
            </button>
          </div>
        ) : null}

        <button
          type="button"
          onClick={onOpenAddPrinter}
          className="inline-flex items-center gap-1.5 rounded-xl bg-bambu px-3 py-2 text-xs font-semibold text-slate-950 transition hover:bg-bambuHover sm:px-3.5"
        >
          <Plus className="h-4 w-4" />
          <span>Add Printer</span>
        </button>
      </div>
    </header>
  );
};
