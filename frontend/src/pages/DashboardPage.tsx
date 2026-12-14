import React from "react";
import { Droplets, Plus, Sparkles, Thermometer } from "lucide-react";
import type { AmsSlot, Printer, PrintJob } from "../types";
import { ActivePrintCard } from "../components/ActivePrintCard";
import { SlotCard } from "../components/SlotCard";

interface DashboardPageProps {
  printer: Printer | null;
  activeJob: PrintJob | null;
  viewMode: "grouped" | "compact";
  onSelectSlot: (slot: AmsSlot) => void;
  onOpenAddPrinter: () => void;
  onSeedDemo: () => void;
}

export const DashboardPage: React.FC<DashboardPageProps> = ({
  printer,
  activeJob,
  viewMode,
  onSelectSlot,
  onOpenAddPrinter,
  onSeedDemo,
}) => {
  if (!printer) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center p-4 text-center sm:p-10">
        <div className="max-w-md rounded-2xl border border-borderSubtle bg-surface p-6 sm:p-8">
          <h1 className="text-xl font-bold text-slate-100">Welcome to Bambu SpoolBridge</h1>
          <p className="mt-2 text-sm text-slate-400">
            Connect your Bambu Lab printer via LAN IP &amp; Access Code to auto-discover all connected AMS, AMS 2 Pro, AMS HT, and External Spool slots dynamically (1 to 24+ spools).
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <button
              type="button"
              onClick={onOpenAddPrinter}
              className="inline-flex items-center gap-2 rounded-xl bg-bambu px-4 py-2.5 text-sm font-semibold text-slate-950 hover:bg-bambuHover"
            >
              <Plus className="h-4 w-4" />
              Add Bambu Printer
            </button>
            <button
              type="button"
              onClick={onSeedDemo}
              className="inline-flex items-center gap-2 rounded-xl border border-borderSubtle bg-surfaceElevated px-4 py-2.5 text-sm font-medium text-slate-200 hover:border-slate-500"
            >
              <Sparkles className="h-4 w-4 text-bambu" />
              Load 10-Spool Demo
            </button>
          </div>
        </div>
      </div>
    );
  }

  const allSlots = printer.ams_units.flatMap((u) =>
    u.slots.map((s) => ({ slot: s, unit: u }))
  );
  const amsSlotCount = printer.ams_units
    .filter((u) => u.unit_type !== "External")
    .reduce((acc, u) => acc + u.slots.length, 0);
  const hasExternal = printer.ams_units.some((u) => u.unit_type === "External");
  const multiSlotUnits = printer.ams_units.filter((u) => u.slots.length > 1);
  const singleSlotUnits = printer.ams_units.filter((u) => u.slots.length <= 1);

  return (
    <div className="grid grid-cols-1 gap-4 p-4 sm:gap-6 sm:p-6 xl:grid-cols-12">
      {/* Left/Center: Dynamic Multi-AMS Units (scales 1 to 24+ spools) */}
      <div className="space-y-4 xl:col-span-8">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-lg font-semibold text-slate-100">
              Connected Filament Units — {amsSlotCount} AMS Slot{amsSlotCount === 1 ? "" : "s"}
              {hasExternal ? " + External" : ""} (Dynamic Auto-Detected)
            </h1>
            <p className="mt-0.5 text-xs text-slate-400">
              Click any slot to link a Spoolman spool or resolve a detected roll swap.
            </p>
          </div>
          <span className="rounded-full border border-borderSubtle bg-surface px-3 py-1 font-mono text-xs text-slate-300">
            {allSlots.length} Spool{allSlots.length === 1 ? "" : "s"} Total
          </span>
        </div>

        {allSlots.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-borderSubtle bg-surface/60 p-10 text-center">
            <p className="text-sm font-medium text-slate-300">Waiting for MQTT AMS Telemetry…</p>
            <p className="mt-1 text-xs text-slate-500">
              Once {printer.name} publishes its first state report, every connected AMS / AMS 2 Pro / AMS HT / External Spool slot will appear here automatically.
            </p>
          </div>
        ) : viewMode === "compact" ? (
          /* Dense Compact Grid for 1 to 24+ spools at a glance */
          <div className="rounded-2xl border border-borderSubtle bg-surface p-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
              {allSlots.map(({ slot }) => (
                <SlotCard
                  key={slot.id}
                  slot={slot}
                  compact
                  isActiveExtruding={printer.active_tray_id === slot.global_tray_id}
                  onSelectSlot={onSelectSlot}
                />
              ))}
            </div>
          </div>
        ) : (
          /* Grouped by physical AMS unit */
          <div className="space-y-4">
            {multiSlotUnits.map((unit) => (
              <section
                key={unit.id}
                className="rounded-2xl border border-borderSubtle bg-surface p-4"
              >
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full bg-bambu" />
                    <h2 className="text-sm font-semibold text-slate-100">
                      {unit.label} ({unit.slots.length} Slots)
                    </h2>
                  </div>
                  <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
                    {unit.humidity !== null ? (
                      <span className="inline-flex items-center gap-1">
                        <Droplets className="h-3.5 w-3.5 text-sky-400" />
                        {unit.humidity > 5 ? `${unit.humidity}% RH` : `Humidity Lv.${unit.humidity}`}
                      </span>
                    ) : null}
                    {unit.temperature !== null ? (
                      <span className="inline-flex items-center gap-1">
                        <Thermometer className="h-3.5 w-3.5 text-orange-400" />
                        {unit.temperature.toFixed(1)}°C
                      </span>
                    ) : null}
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  {unit.slots.map((slot) => (
                    <SlotCard
                      key={slot.id}
                      slot={slot}
                      isActiveExtruding={printer.active_tray_id === slot.global_tray_id}
                      onSelectSlot={onSelectSlot}
                    />
                  ))}
                </div>
              </section>
            ))}

            {singleSlotUnits.length > 0 ? (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {singleSlotUnits.map((unit) => (
                  <section
                    key={unit.id}
                    className="rounded-2xl border border-borderSubtle bg-surface p-4"
                  >
                    <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="h-2 w-2 rounded-full bg-bambu" />
                        <h2 className="text-sm font-semibold text-slate-100">
                          {unit.label}
                          {unit.unit_type !== "External" ? ` (${unit.slots.length} Slot)` : ""}
                        </h2>
                      </div>
                      <div className="flex items-center gap-3 font-mono text-[11px] text-slate-400">
                        {unit.humidity !== null ? (
                          <span className="inline-flex items-center gap-1">
                            <Droplets className="h-3.5 w-3.5 text-sky-400" />
                            {unit.humidity > 5 ? `${unit.humidity}% RH` : `Humidity Lv.${unit.humidity}`}
                          </span>
                        ) : null}
                        {unit.temperature !== null ? (
                          <span className="inline-flex items-center gap-1">
                            <Thermometer className="h-3.5 w-3.5 text-orange-400" />
                            {unit.temperature.toFixed(1)}°C
                          </span>
                        ) : null}
                      </div>
                    </div>
                    {unit.slots.map((slot) => (
                      <SlotCard
                        key={slot.id}
                        slot={slot}
                        horizontal
                        dryingTemp={unit.drying_active ? unit.drying_temp : null}
                        isActiveExtruding={printer.active_tray_id === slot.global_tray_id}
                        onSelectSlot={onSelectSlot}
                      />
                    ))}
                  </section>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </div>

      {/* Right: Active Print Job Card */}
      <div className="xl:col-span-4">
        <ActivePrintCard printer={printer} activeJob={activeJob} />
      </div>
    </div>
  );
};
