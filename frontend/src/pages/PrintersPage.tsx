import React, { useState } from "react";
import { AlertCircle, CheckCircle2, Cloud, Network, Plus, Sparkles, Trash2, Wifi, WifiOff } from "lucide-react";
import { api } from "../lib/api";
import type { Printer } from "../types";

interface PrintersPageProps {
  printers: Printer[];
  onRefresh: () => void;
  onOpenAddPrinter: () => void;
  onSeedDemo: () => void;
}

export const PrintersPage: React.FC<PrintersPageProps> = ({
  printers,
  onRefresh,
  onOpenAddPrinter,
  onSeedDemo,
}) => {
  const [testResults, setTestResults] = useState<Record<number, { ok: boolean; detail: string }>>({});

  const handleTest = async (id: number) => {
    setTestResults((prev) => ({ ...prev, [id]: { ok: true, detail: "Testing TLS MQTT :8883…" } }));
    try {
      const res = await api.testPrinter(id);
      setTestResults((prev) => ({ ...prev, [id]: { ok: res.reachable, detail: res.detail } }));
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [id]: { ok: false, detail: err instanceof Error ? err.message : "Test failed" },
      }));
    }
  };

  const handleDelete = async (id: number, name: string) => {
    if (!window.confirm(`Remove printer "${name}" and its local history?`)) return;
    await api.deletePrinter(id);
    onRefresh();
  };

  return (
    <div className="space-y-4 p-4 sm:space-y-6 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Printers &amp; AMS Units</h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Manage local LAN and Bambu Cloud MQTT connections. Connected AMS, AMS 2 Pro, AMS HT, and External Spool units are discovered automatically.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={onSeedDemo}
            className="inline-flex items-center gap-1.5 rounded-xl border border-borderSubtle bg-surface px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surfaceElevated"
          >
            <Sparkles className="h-3.5 w-3.5 text-bambu" />
            Seed 10-Spool Demo
          </button>
          <button
            type="button"
            onClick={onOpenAddPrinter}
            className="inline-flex items-center gap-1.5 rounded-xl bg-bambu px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-bambuHover"
          >
            <Plus className="h-4 w-4" />
            Add Printer
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {printers.map((p) => {
          const totalSlots = p.ams_units.reduce((acc, u) => acc + u.slots.length, 0);
          return (
            <div key={p.id} className="rounded-2xl border border-borderSubtle bg-surface p-4 sm:p-5">
              <div className="flex flex-wrap items-start justify-between gap-2.5 sm:gap-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-semibold text-slate-100">{p.name}</h2>
                    <span
                      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                        p.connection_mode === "cloud"
                          ? "bg-sky-500/15 text-sky-300"
                          : "bg-slate-800 text-slate-300"
                      }`}
                    >
                      {p.connection_mode === "cloud" ? (
                        <Cloud className="h-3 w-3" />
                      ) : (
                        <Network className="h-3 w-3" />
                      )}
                      {p.connection_mode === "cloud" ? "Cloud" : "LAN"}
                    </span>
                  </div>
                  <p className="mt-0.5 font-mono text-xs text-slate-400">
                    {p.model} ·{" "}
                    {p.connection_mode === "cloud"
                      ? p.ip_address
                        ? `Bambu Cloud + ${p.ip_address}`
                        : "Bambu Cloud MQTT"
                      : p.ip_address}{" "}
                    · SN {p.serial_number}
                  </p>
                </div>
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                    p.connected ? "bg-bambu/15 text-emerald-300" : "bg-slate-800 text-slate-400"
                  }`}
                >
                  {p.connected ? <Wifi className="h-3.5 w-3.5" /> : <WifiOff className="h-3.5 w-3.5" />}
                  {p.connected ? "Connected" : "Offline"}
                </span>
              </div>

              <div className="mt-4 flex flex-wrap gap-2">
                {p.ams_units.map((u) => (
                  <span
                    key={u.id}
                    className="rounded-lg border border-borderSubtle bg-canvas px-2.5 py-1 font-mono text-[11px] text-slate-300"
                  >
                    {u.label} ({u.slots.length})
                  </span>
                ))}
                {totalSlots === 0 ? (
                  <span className="text-xs text-slate-500">No AMS units reported yet</span>
                ) : null}
              </div>

              {testResults[p.id] ? (
                <p
                  className={`mt-3 flex items-center gap-1.5 rounded-lg bg-canvas px-3 py-2 font-mono text-xs ${
                    testResults[p.id].ok ? "text-slate-300" : "text-amber-300"
                  }`}
                >
                  {testResults[p.id].ok ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-bambu" />
                  ) : (
                    <AlertCircle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                  )}
                  {testResults[p.id].detail}
                </p>
              ) : null}

              <div className="mt-4 flex items-center justify-end gap-2 border-t border-borderSubtle pt-3">
                <button
                  type="button"
                  onClick={() => handleTest(p.id)}
                  className="rounded-xl border border-borderSubtle px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-surfaceElevated"
                >
                  Test MQTT TLS
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(p.id, p.name)}
                  className="inline-flex items-center gap-1 rounded-xl border border-red-500/30 px-3 py-1.5 text-xs font-medium text-red-300 hover:bg-red-500/10"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Remove
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
