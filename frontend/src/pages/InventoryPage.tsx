import React, { useEffect, useMemo, useState } from "react";
import { Disc3, Radio, RefreshCw, Search } from "lucide-react";
import { api } from "../lib/api";
import { formatUnitAndSlot } from "../lib/slotFormat";
import type { Printer, SpoolmanSpool } from "../types";

interface InventoryPageProps {
  printers: Printer[];
}

export const InventoryPage: React.FC<InventoryPageProps> = ({ printers }) => {
  const [spools, setSpools] = useState<SpoolmanSpool[]>([]);
  const [search, setSearch] = useState("");
  const [mountedOnly, setMountedOnly] = useState(false);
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

  const mountedBySpoolId = useMemo(() => {
    const map = new Map<number, string[]>();
    for (const p of printers) {
      for (const unit of p.ams_units) {
        for (const slot of unit.slots) {
          if (slot.spoolman_spool_id) {
            const loc = `${p.name} · ${formatUnitAndSlot(unit, slot)}`;
            const list = map.get(slot.spoolman_spool_id) || [];
            if (!list.includes(loc)) {
              list.push(loc);
              map.set(slot.spoolman_spool_id, list);
            }
          }
        }
      }
    }
    return map;
  }, [printers]);

  const mountedCount = useMemo(
    () => spools.filter((s) => mountedBySpoolId.has(s.id)).length,
    [spools, mountedBySpoolId]
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return spools.filter((s) => {
      if (mountedOnly && !mountedBySpoolId.has(s.id)) return false;
      if (!q) return true;
      const mountedText = (mountedBySpoolId.get(s.id) || []).join(" ").toLowerCase();
      return (
        s.display_name.toLowerCase().includes(q) ||
        s.material.toLowerCase().includes(q) ||
        s.vendor.toLowerCase().includes(q) ||
        String(s.id).includes(q) ||
        mountedText.includes(q)
      );
    });
  }, [spools, search, mountedOnly, mountedBySpoolId]);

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

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[260px] max-w-md flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by spool #ID, brand, material, name, or AMS slot…"
            className="w-full rounded-xl border border-borderSubtle bg-surface py-2.5 pl-9 pr-3 text-sm text-slate-100 outline-none focus:border-bambu"
          />
        </div>
        <button
          type="button"
          onClick={() => setMountedOnly((v) => !v)}
          className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2.5 text-xs font-medium transition ${
            mountedOnly
              ? "border-bambu/50 bg-bambu/15 text-emerald-300"
              : "border-borderSubtle bg-surface text-slate-300 hover:bg-surfaceElevated"
          }`}
        >
          <Disc3 className="h-3.5 w-3.5" />
          Mounted ({mountedCount})
        </button>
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
            const mountedLocations = mountedBySpoolId.get(s.id) || [];
            const isMounted = mountedLocations.length > 0;
            return (
              <div
                key={s.id}
                className={`rounded-2xl border bg-surface p-4 transition ${
                  isMounted ? "border-bambu/45" : "border-borderSubtle"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2.5">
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
                      className="inline-flex shrink-0 items-center gap-1 rounded-md bg-bambu/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300"
                    >
                      <Radio className="h-2.5 w-2.5" />
                      RFID
                    </span>
                  ) : null}
                </div>

                {isMounted ? (
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {mountedLocations.map((loc) => (
                      <span
                        key={loc}
                        className="inline-flex items-center gap-1 rounded-md border border-bambu/35 bg-bambu/10 px-2 py-0.5 font-mono text-[10px] font-medium text-emerald-300"
                      >
                        <Disc3 className="h-2.5 w-2.5 shrink-0" />
                        Mounted · {loc}
                      </span>
                    ))}
                  </div>
                ) : null}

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
