import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Disc3,
  LayoutGrid,
  List,
  MapPin,
  Radio,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { formatUnitAndSlot } from "../lib/slotFormat";
import type { Printer, SpoolmanSpool } from "../types";

interface InventoryPageProps {
  printers: Printer[];
}

type ViewMode = "grid" | "list";
type MountFilter = "all" | "mounted" | "unmounted";
type SortField =
  | "id"
  | "name"
  | "material"
  | "vendor"
  | "remaining_weight"
  | "remaining_pct"
  | "mounted";
type SortDirection = "asc" | "desc";

const VIEW_MODE_KEY = "bambu_spoolbridge_inventory_view";

const getRemainingPct = (s: SpoolmanSpool): number =>
  s.initial_weight > 0
    ? Math.max(0, Math.min(100, Math.round((s.remaining_weight / s.initial_weight) * 100)))
    : 0;

export const InventoryPage: React.FC<InventoryPageProps> = ({ printers }) => {
  const [spools, setSpools] = useState<SpoolmanSpool[]>([]);
  const [search, setSearch] = useState("");
  const [mountFilter, setMountFilter] = useState<MountFilter>("all");
  const [materialFilter, setMaterialFilter] = useState<string>("all");
  const [vendorFilter, setVendorFilter] = useState<string>("all");
  const [rfidOnly, setRfidOnly] = useState(false);
  const [sortField, setSortField] = useState<SortField>("id");
  const [sortDirection, setSortDirection] = useState<SortDirection>("asc");
  const [viewMode, setViewMode] = useState<ViewMode>(() => {
    try {
      const saved = window.localStorage.getItem(VIEW_MODE_KEY);
      return saved === "list" ? "list" : "grid";
    } catch {
      return "grid";
    }
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const handleViewModeChange = (mode: ViewMode) => {
    setViewMode(mode);
    try {
      window.localStorage.setItem(VIEW_MODE_KEY, mode);
    } catch {
      // Ignore storage errors
    }
  };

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

  const rfidCount = useMemo(() => spools.filter((s) => Boolean(s.rfid_tag)).length, [spools]);

  const materials = useMemo(() => {
    const set = new Set<string>();
    for (const s of spools) {
      if (s.material) set.add(s.material);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [spools]);

  const vendors = useMemo(() => {
    const set = new Set<string>();
    for (const s of spools) {
      if (s.vendor) set.add(s.vendor);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [spools]);

  const hasActiveFilters =
    search.trim() !== "" ||
    mountFilter !== "all" ||
    materialFilter !== "all" ||
    vendorFilter !== "all" ||
    rfidOnly;

  const clearFilters = () => {
    setSearch("");
    setMountFilter("all");
    setMaterialFilter("all");
    setVendorFilter("all");
    setRfidOnly(false);
  };

  const handleColumnSort = (field: SortField) => {
    if (sortField === field) {
      setSortDirection((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortField(field);
      setSortDirection(field === "remaining_weight" || field === "remaining_pct" || field === "mounted" ? "desc" : "asc");
    }
  };

  const filteredAndSorted = useMemo(() => {
    const q = search.trim().toLowerCase();
    const filtered = spools.filter((s) => {
      const isMounted = mountedBySpoolId.has(s.id);
      if (mountFilter === "mounted" && !isMounted) return false;
      if (mountFilter === "unmounted" && isMounted) return false;
      if (materialFilter !== "all" && s.material !== materialFilter) return false;
      if (vendorFilter !== "all" && s.vendor !== vendorFilter) return false;
      if (rfidOnly && !s.rfid_tag) return false;
      if (!q) return true;
      const mountedText = (mountedBySpoolId.get(s.id) || []).join(" ").toLowerCase();
      return (
        s.display_name.toLowerCase().includes(q) ||
        s.material.toLowerCase().includes(q) ||
        s.vendor.toLowerCase().includes(q) ||
        (s.location || "").toLowerCase().includes(q) ||
        (s.rfid_tag || "").toLowerCase().includes(q) ||
        String(s.id).includes(q) ||
        mountedText.includes(q)
      );
    });

    const dir = sortDirection === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      let cmp = 0;
      switch (sortField) {
        case "id":
          cmp = a.id - b.id;
          break;
        case "name":
          cmp = a.display_name.localeCompare(b.display_name);
          break;
        case "material":
          cmp = a.material.localeCompare(b.material) || a.display_name.localeCompare(b.display_name);
          break;
        case "vendor":
          cmp = (a.vendor || "").localeCompare(b.vendor || "") || a.display_name.localeCompare(b.display_name);
          break;
        case "remaining_weight":
          cmp = a.remaining_weight - b.remaining_weight;
          break;
        case "remaining_pct":
          cmp = getRemainingPct(a) - getRemainingPct(b);
          break;
        case "mounted": {
          const aMounted = mountedBySpoolId.has(a.id) ? 1 : 0;
          const bMounted = mountedBySpoolId.has(b.id) ? 1 : 0;
          cmp = aMounted - bMounted || a.id - b.id;
          break;
        }
      }
      return cmp * dir;
    });
  }, [
    spools,
    search,
    mountFilter,
    materialFilter,
    vendorFilter,
    rfidOnly,
    mountedBySpoolId,
    sortField,
    sortDirection,
  ]);

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) {
      return <ArrowUpDown className="h-3 w-3 text-slate-600" />;
    }
    return sortDirection === "asc" ? (
      <ArrowUp className="h-3 w-3 text-emerald-300" />
    ) : (
      <ArrowDown className="h-3 w-3 text-emerald-300" />
    );
  };

  return (
    <div className="space-y-4 p-4 sm:space-y-6 sm:p-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Spoolman Inventory</h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Live view of active spools synced from your Spoolman instance, including saved Bambu RFID tags.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          {/* Grid / List View Toggle */}
          <div className="inline-flex rounded-xl border border-borderSubtle bg-surface p-0.5 text-xs">
            <button
              type="button"
              onClick={() => handleViewModeChange("grid")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-medium transition ${
                viewMode === "grid"
                  ? "bg-surfaceElevated text-slate-100"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" />
              Grid
            </button>
            <button
              type="button"
              onClick={() => handleViewModeChange("list")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-medium transition ${
                viewMode === "list"
                  ? "bg-surfaceElevated text-slate-100"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <List className="h-3.5 w-3.5" />
              List
            </button>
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
      </div>

      {/* Filter & Sort Toolbar */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
          {/* Search */}
          <div className="relative w-full sm:min-w-[240px] sm:flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter by spool #ID, brand, material, name, location, or AMS slot…"
              className="w-full rounded-xl border border-borderSubtle bg-surface py-2 pl-9 pr-3 text-sm text-slate-100 outline-none focus:border-bambu"
            />
          </div>

          {/* Material Filter */}
          <select
            aria-label="Filter by material"
            value={materialFilter}
            onChange={(e) => setMaterialFilter(e.target.value)}
            className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-bambu"
          >
            <option value="all">All Materials</option>
            {materials.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>

          {/* Vendor Filter */}
          {vendors.length > 0 ? (
            <select
              aria-label="Filter by brand"
              value={vendorFilter}
              onChange={(e) => setVendorFilter(e.target.value)}
              className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-bambu"
            >
              <option value="all">All Brands</option>
              {vendors.map((v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
            </select>
          ) : null}

          {/* Mount Status Filter */}
          <select
            aria-label="Filter by mount status"
            value={mountFilter}
            onChange={(e) => setMountFilter(e.target.value as MountFilter)}
            className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-bambu"
          >
            <option value="all">All Status ({spools.length})</option>
            <option value="mounted">Mounted ({mountedCount})</option>
            <option value="unmounted">Unmounted ({spools.length - mountedCount})</option>
          </select>

          {/* RFID Filter Toggle */}
          <button
            type="button"
            onClick={() => setRfidOnly((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium transition ${
              rfidOnly
                ? "border-bambu/50 bg-bambu/15 text-emerald-300"
                : "border-borderSubtle bg-surface text-slate-300 hover:bg-surfaceElevated"
            }`}
          >
            <Radio className="h-3.5 w-3.5" />
            RFID ({rfidCount})
          </button>

          {/* Sort Controls */}
          <div className="flex items-center gap-1.5">
            <select
              aria-label="Sort spools by"
              value={sortField}
              onChange={(e) => setSortField(e.target.value as SortField)}
              className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-bambu"
            >
              <option value="id">Sort: Spool #ID</option>
              <option value="name">Sort: Name</option>
              <option value="material">Sort: Material</option>
              <option value="vendor">Sort: Brand</option>
              <option value="remaining_weight">Sort: Remaining (g)</option>
              <option value="remaining_pct">Sort: Remaining (%)</option>
              <option value="mounted">Sort: Mounted</option>
            </select>

            <button
              type="button"
              onClick={() => setSortDirection((d) => (d === "asc" ? "desc" : "asc"))}
              title={sortDirection === "asc" ? "Ascending — click for Descending" : "Descending — click for Ascending"}
              aria-label={`Sort direction: ${sortDirection === "asc" ? "Ascending" : "Descending"}`}
              className="inline-flex items-center gap-1 rounded-xl border border-borderSubtle bg-surface px-2.5 py-2 text-xs font-medium text-slate-200 hover:bg-surfaceElevated"
            >
              {sortDirection === "asc" ? (
                <>
                  <ArrowUp className="h-3.5 w-3.5" />
                  Asc
                </>
              ) : (
                <>
                  <ArrowDown className="h-3.5 w-3.5" />
                  Desc
                </>
              )}
            </button>
          </div>
        </div>

        {/* Result Count & Clear Filters */}
        {!loading ? (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
            <span>
              Showing <span className="font-mono font-medium text-slate-200">{filteredAndSorted.length}</span> of{" "}
              <span className="font-mono font-medium text-slate-200">{spools.length}</span> spools
            </span>
            {hasActiveFilters ? (
              <button
                type="button"
                onClick={clearFilters}
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-emerald-300 hover:bg-surface"
              >
                <X className="h-3.5 w-3.5" />
                Clear filters
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {error ? (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-200">
          {error} — Configure your Spoolman URL in Settings.
        </div>
      ) : null}

      {/* Content */}
      {loading ? (
        <p className="text-xs text-slate-400">Loading spools…</p>
      ) : filteredAndSorted.length === 0 ? (
        <div className="rounded-2xl border border-borderSubtle bg-surface p-8 text-center">
          <p className="text-sm font-medium text-slate-300">No spools match the current filters.</p>
          {hasActiveFilters ? (
            <button
              type="button"
              onClick={clearFilters}
              className="mt-3 inline-flex items-center gap-1.5 rounded-xl border border-borderSubtle bg-surfaceElevated px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-bambu/50"
            >
              <X className="h-3.5 w-3.5" />
              Reset filters
            </button>
          ) : null}
        </div>
      ) : viewMode === "grid" ? (
        /* Grid View */
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {filteredAndSorted.map((s) => {
            const pct = getRemainingPct(s);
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
                        {s.location ? (
                          <span className="ml-1.5 inline-flex items-center gap-0.5 text-slate-500">
                            · <MapPin className="inline h-2.5 w-2.5" /> {s.location}
                          </span>
                        ) : null}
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
          })}
        </div>
      ) : (
        /* List View */
        <>
          {/* Mobile Stacked List */}
          <div className="divide-y divide-borderSubtle overflow-hidden rounded-2xl border border-borderSubtle bg-surface md:hidden">
            {filteredAndSorted.map((s) => {
              const pct = getRemainingPct(s);
              const mountedLocations = mountedBySpoolId.get(s.id) || [];
              const isMounted = mountedLocations.length > 0;
              return (
                <div
                  key={s.id}
                  className={`space-y-2.5 p-3.5 ${isMounted ? "bg-bambu/[0.04]" : ""}`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span
                        className="h-6 w-6 shrink-0 rounded-full ring-2 ring-white/10"
                        style={{ backgroundColor: s.color_hex }}
                      />
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-slate-100">
                          <span className="font-mono text-slate-400">#{s.id}</span> {s.display_name}
                        </p>
                        <p className="font-mono text-[11px] text-slate-400">
                          {s.material} · {s.density} g/cm³
                          {s.location ? (
                            <span className="ml-1.5 inline-flex items-center gap-0.5 text-slate-500">
                              · <MapPin className="inline h-2.5 w-2.5" /> {s.location}
                            </span>
                          ) : null}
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
                    <div className="flex flex-wrap gap-1.5">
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

                  <div>
                    <div className="flex justify-between font-mono text-xs text-slate-300 tabular-nums">
                      <span>{s.remaining_weight.toFixed(0)}g left</span>
                      <span className="text-slate-500">{pct}%</span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${pct}%`, backgroundColor: s.color_hex }}
                      />
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Desktop Table List */}
          <div className="hidden overflow-x-auto rounded-2xl border border-borderSubtle bg-surface md:block">
            <table className="w-full min-w-[760px] border-collapse text-left">
            <thead>
              <tr className="border-b border-borderSubtle bg-[#0B0F14]/60 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => handleColumnSort("id")}
                    className="inline-flex items-center gap-1 hover:text-slate-200"
                  >
                    Spool
                    {renderSortIcon("id")}
                  </button>
                </th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => handleColumnSort("material")}
                    className="inline-flex items-center gap-1 hover:text-slate-200"
                  >
                    Material & Density
                    {renderSortIcon("material")}
                  </button>
                </th>
                <th className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => handleColumnSort("mounted")}
                    className="inline-flex items-center gap-1 hover:text-slate-200"
                  >
                    Status & Tags
                    {renderSortIcon("mounted")}
                  </button>
                </th>
                <th className="w-52 px-4 py-3">
                  <button
                    type="button"
                    onClick={() => handleColumnSort("remaining_weight")}
                    className="inline-flex items-center gap-1 hover:text-slate-200"
                  >
                    Remaining
                    {renderSortIcon("remaining_weight")}
                  </button>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-borderSubtle">
              {filteredAndSorted.map((s) => {
                const pct = getRemainingPct(s);
                const mountedLocations = mountedBySpoolId.get(s.id) || [];
                const isMounted = mountedLocations.length > 0;
                return (
                  <tr
                    key={s.id}
                    className={`transition hover:bg-surfaceElevated/60 ${
                      isMounted ? "bg-bambu/[0.04]" : ""
                    }`}
                  >
                    {/* Spool Identity */}
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-3">
                        <span
                          className="h-6 w-6 shrink-0 rounded-full ring-2 ring-white/10"
                          style={{ backgroundColor: s.color_hex }}
                        />
                        <div className="min-w-0">
                          <p className="truncate text-sm font-semibold text-slate-100">
                            <span className="font-mono text-slate-400">#{s.id}</span> {s.display_name}
                          </p>
                          {s.location ? (
                            <p className="mt-0.5 flex items-center gap-1 font-mono text-[11px] text-slate-500">
                              <MapPin className="h-2.5 w-2.5 shrink-0" />
                              {s.location}
                            </p>
                          ) : null}
                        </div>
                      </div>
                    </td>

                    {/* Material & Density */}
                    <td className="px-4 py-3">
                      <p className="font-mono text-xs text-slate-200">{s.material}</p>
                      <p className="font-mono text-[11px] text-slate-400">{s.density} g/cm³</p>
                    </td>

                    {/* Mounted Locations & RFID Tag */}
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {mountedLocations.map((loc) => (
                          <span
                            key={loc}
                            className="inline-flex items-center gap-1 rounded-md border border-bambu/35 bg-bambu/10 px-2 py-0.5 font-mono text-[10px] font-medium text-emerald-300"
                          >
                            <Disc3 className="h-2.5 w-2.5 shrink-0" />
                            Mounted · {loc}
                          </span>
                        ))}
                        {s.rfid_tag ? (
                          <span
                            title={`RFID: ${s.rfid_tag}`}
                            className="inline-flex shrink-0 items-center gap-1 rounded-md bg-bambu/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300"
                          >
                            <Radio className="h-2.5 w-2.5" />
                            RFID
                          </span>
                        ) : null}
                        {!isMounted && !s.rfid_tag ? (
                          <span className="font-mono text-[11px] text-slate-500">Unmounted</span>
                        ) : null}
                      </div>
                    </td>

                    {/* Remaining Weight & Progress */}
                    <td className="px-4 py-3">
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
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        </>
      )}
    </div>
  );
};
