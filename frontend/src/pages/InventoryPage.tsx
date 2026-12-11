import React, { useEffect, useMemo, useState } from "react";
import { Radio, RefreshCw, Search } from "lucide-react";
import { api } from "../lib/api";
import type { SpoolmanSpool } from "../types";

export const InventoryPage: React.FC = () => {
  const [spools, setSpools] = useState<SpoolmanSpool[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      setSpools(await api.listSpools());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load Spoolman spools");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return spools;
    return spools.filter(
      (s) =>
        s.display_name.toLowerCase().includes(q) ||
        s.material.toLowerCase().includes(q) ||
        s.vendor.toLowerCase().includes(q) ||
        String(s.id).includes(q)
    );
  }, [spools, search]);

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Spoolman Inventory</h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Live view of active spools synced from your Spoolman instance, including saved Bambu RFID tags.
          </p>
        </div>
        <button
          type="button"
          onClick={load}
          className="inline-flex items-center gap-1.5 rounded-xl border border-borderSubtle bg-surface px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surfaceElevated"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      <div className="relative max-w-md">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter by spool #ID, brand, material, or name…"
          className="w-full rounded-xl border border-borderSubtle bg-surface py-2.5 pl-9 pr-3 text-sm text-slate-100 outline-none focus:border-bambu"
        />
      </div>

      {error ? (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-200">
          {error} — Configure your Spoolman URL in Settings.
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {loading ? (
          <p className="text-xs text-slate-400">Loading spools…</p>
        ) : (
          filtered.map((s) => {
            const pct =
              s.initial_weight > 0
                ? Math.max(0, Math.min(100, Math.round((s.remaining_weight / s.initial_weight) * 100)))
                : 0;
            return (
              <div key={s.id} className="rounded-2xl border border-borderSubtle bg-surface p-4">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    <span
                      className="h-7 w-7 shrink-0 rounded-full ring-2 ring-white/10"
                      style={{ backgroundColor: s.color_hex }}
                    />
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-100">
                        <span className="font-mono text-slate-400">#{s.id}</span> {s.display_name}
                      </p>
                      <p className="font-mono text-[11px] text-slate-400">
                        {s.material} · {s.density} g/cm³
                      </p>
                    </div>
                  </div>
                  {s.rfid_tag ? (
                    <span
                      title={`RFID: ${s.rfid_tag}`}
                      className="inline-flex items-center gap-1 rounded-md bg-bambu/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300"
                    >
                      <Radio className="h-2.5 w-2.5" />
                      RFID
                    </span>
                  ) : null}
                </div>

                <div className="mt-3">
                  <div className="flex justify-between font-mono text-xs text-slate-300 tabular-nums">
                    <span>{s.remaining_weight.toFixed(0)}g left</span>
                    <span className="text-slate-500">{pct}%</span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full"
                      style={{ width: `${pct}%`, backgroundColor: s.color_hex }}
                    />
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
