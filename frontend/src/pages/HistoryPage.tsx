import React, { useEffect, useRef, useState } from "react";
import { AlertCircle, ArrowRight, Box, CheckCircle2, Download, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import { resolveDeductionSlotLabel } from "../lib/slotFormat";
import type { FilamentDeduction, HistoryKpis, Printer, PrintJob } from "../types";
import { ReassignModal } from "../components/ReassignModal";
import { TrackingModeBadge } from "../components/TrackingModeBadge";

interface HistoryPageProps {
  printers: Printer[];
  refreshToken: number;
  onHistoryChanged: () => void;
}

export const HistoryPage: React.FC<HistoryPageProps> = ({
  printers,
  refreshToken,
  onHistoryChanged,
}) => {
  const [days, setDays] = useState(30);
  const [printerFilter, setPrinterFilter] = useState<number | undefined>(undefined);
  const [jobs, setJobs] = useState<PrintJob[]>([]);
  const [kpis, setKpis] = useState<HistoryKpis | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [editing, setEditing] = useState<{
    deduction: FilamentDeduction;
    filename: string;
    printerId: number;
  } | null>(null);
  const requestSeqRef = useRef(0);

  const loadData = async (showSpinner = false) => {
    const seq = ++requestSeqRef.current;
    if (showSpinner) {
      setInitialLoading(true);
    }
    try {
      const [h, k] = await Promise.all([
        api.listHistory(days, printerFilter),
        api.getKpis(days, printerFilter),
      ]);
      if (seq !== requestSeqRef.current) return;
      setJobs(h);
      setKpis(k);
    } finally {
      if (seq === requestSeqRef.current) {
        setInitialLoading(false);
      }
    }
  };

  useEffect(() => {
    loadData(kpis === null);
  }, [days, printerFilter]);

  useEffect(() => {
    if (refreshToken > 0) {
      loadData(false);
    }
  }, [refreshToken]);

  const statusBadge = (job: PrintJob) => {
    if (job.auto_refill_occurred) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-cyan-500/15 px-2.5 py-1 text-xs font-medium text-cyan-300">
          Auto-Refill Swapped
        </span>
      );
    }
    if (job.status === "completed") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-bambu/15 px-2.5 py-1 text-xs font-medium text-emerald-300">
          Completed
        </span>
      );
    }
    if (job.status === "printing") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-blue-500/15 px-2.5 py-1 text-xs font-medium text-blue-300">
          Printing · {job.progress_percent}%
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-1 text-xs font-medium text-amber-300">
        Canceled · {job.progress_percent}% Scaled
      </span>
    );
  };

  return (
    <div className="space-y-4 p-4 sm:space-y-6 sm:p-6">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Print History &amp; Usage Ledger</h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Track filament consumption, Spoolman deductions, and retroactively reassign any mis-mapped spool.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-bambu"
          >
            <option value={7}>Last 7 Days</option>
            <option value={30}>Last 30 Days</option>
            <option value={90}>Last 90 Days</option>
            <option value={0}>All Time</option>
          </select>

          <select
            value={printerFilter ?? ""}
            onChange={(e) => setPrinterFilter(e.target.value ? Number(e.target.value) : undefined)}
            className="rounded-xl border border-borderSubtle bg-surface px-3 py-2 text-xs font-medium text-slate-200 outline-none focus:border-bambu"
          >
            <option value="">All Printers</option>
            {printers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <a
            href={`/api/history/export.csv?days=${days}${printerFilter ? `&printer_id=${printerFilter}` : ""}`}
            className="inline-flex items-center gap-1.5 rounded-xl border border-borderSubtle bg-surface px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-surfaceElevated"
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </a>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <div className="rounded-2xl border border-borderSubtle bg-surface p-4">
          <p className="text-xs text-slate-400">Filament Consumed</p>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100 tabular-nums">
            {(kpis?.total_grams_30d ?? 0).toLocaleString()} g
          </p>
          <p className="mt-1 text-[11px] text-emerald-400">Synced with Spoolman</p>
        </div>

        <div className="rounded-2xl border border-borderSubtle bg-surface p-4">
          <p className="text-xs text-slate-400">Prints Tracked</p>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100 tabular-nums">
            {kpis?.prints_tracked_30d ?? 0} jobs
          </p>
          <p className="mt-1 text-[11px] text-slate-400">
            {kpis?.completed_count ?? 0} completed, {kpis?.canceled_count ?? 0} canceled &amp; scaled
          </p>
        </div>

        <div className="rounded-2xl border border-borderSubtle bg-surface p-4">
          <p className="text-xs text-slate-400">Spoolman Sync</p>
          <div className="mt-2 flex items-center gap-2">
            <p className="font-mono text-2xl font-bold text-slate-100 tabular-nums">
              {kpis?.synced_percent ?? 100}%
            </p>
            <CheckCircle2 className="h-5 w-5 text-bambu" />
          </div>
          <p className="mt-1 text-[11px] text-slate-400">
            {kpis?.pending_confirmations
              ? `${kpis.pending_confirmations} pending review`
              : "Real-time ledger verified"}
          </p>
        </div>

        <div className="rounded-2xl border border-borderSubtle bg-surface p-4">
          <p className="text-xs text-slate-400">Auto-Refill Events</p>
          <p className="mt-2 font-mono text-2xl font-bold text-slate-100 tabular-nums">
            {kpis?.auto_refill_events ?? 0} swaps
          </p>
          <p className="mt-1 text-[11px] text-slate-400">AMS backup spool splits</p>
        </div>
      </div>

      {/* Active Print Info Banner */}
      {jobs.some((j) => j.status === "printing") ? (
        <div className="flex items-center gap-3 rounded-xl border border-blue-500/40 bg-blue-500/10 px-4 py-3 text-xs text-blue-200">
          <RefreshCw className="h-4 w-4 shrink-0 animate-spin text-blue-400" />
          <span>
            <strong>Print in progress</strong> — filament usage shown in blue is a live estimate and will be deducted from Spoolman automatically upon completion.
          </span>
        </div>
      ) : null}

      {/* Pending Confirmation Alert */}
      {kpis && kpis.pending_confirmations > 0 ? (
        <div className="flex items-center gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-amber-400" />
          <span>
            <strong>{kpis.pending_confirmations}</strong> filament deduction(s) are held in{" "}
            <strong>Pending Confirmation</strong> due to an unverified spool swap or spool remaining overflow. Click any yellow chip below to assign the right spool and sync Spoolman.
          </span>
        </div>
      ) : null}

      {/* Mobile Print History Cards */}
      <div className="space-y-3 md:hidden">
        {initialLoading ? (
          <div className="rounded-2xl border border-borderSubtle bg-surface px-4 py-8 text-center text-xs text-slate-400">
            Loading print history…
          </div>
        ) : jobs.length === 0 ? (
          <div className="rounded-2xl border border-borderSubtle bg-surface px-4 py-8 text-center text-xs text-slate-400">
            No prints recorded yet. Completed and canceled jobs will appear here automatically.
          </div>
        ) : (
          jobs.map((job) => (
            <div
              key={job.id}
              className="space-y-3 rounded-2xl border border-borderSubtle bg-surface p-4"
            >
              <div className="flex items-start justify-between gap-2.5">
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-borderSubtle bg-canvas">
                    {job.thumbnail_base64 ? (
                      <img src={job.thumbnail_base64} alt="" className="h-full w-full object-contain" />
                    ) : (
                      <Box className="h-5 w-5 text-slate-500" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <p className="truncate font-mono text-xs font-semibold text-slate-100">
                      {job.filename}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      {new Date(job.started_at).toLocaleString()} · {job.printer_name}
                    </p>
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                {statusBadge(job)}
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded-md border border-borderSubtle bg-canvas px-2 py-0.5 font-mono text-[11px] text-slate-300">
                    {job.metadata_source}
                  </span>
                  {job.status !== "completed" ? (
                    <TrackingModeBadge mode={job.tracking_mode} />
                  ) : null}
                </div>
              </div>

              {job.deductions.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  {job.deductions.map((d, idx) => (
                    <React.Fragment key={d.id}>
                      {d.is_auto_refill_part && idx > 0 ? (
                        <ArrowRight className="h-3.5 w-3.5 text-cyan-400" />
                      ) : null}
                      <button
                        type="button"
                        onClick={() =>
                          setEditing({ deduction: d, filename: job.filename, printerId: job.printer_id })
                        }
                        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-xs transition ${
                          job.status === "printing"
                            ? "border-blue-500/40 bg-blue-500/10 text-blue-200 hover:bg-blue-500/20"
                            : d.status === "pending_confirmation"
                            ? "border-amber-500/50 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20"
                            : d.status === "adjusted"
                            ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20"
                            : "border-borderSubtle bg-canvas text-slate-200 hover:border-slate-500"
                        }`}
                      >
                        <span
                          className="h-2.5 w-2.5 rounded-full ring-1 ring-white/20"
                          style={{ backgroundColor: d.color_hex_snapshot }}
                        />
                        <span>
                          {d.spoolman_spool_id
                            ? `#${d.spoolman_spool_id}`
                            : resolveDeductionSlotLabel(
                                d,
                                printers.find((p) => p.id === job.printer_id)
                              )}{" "}
                          {d.material_snapshot} -{d.deducted_grams.toFixed(1)}g
                        </span>
                      </button>
                    </React.Fragment>
                  ))}
                </div>
              ) : null}

              {job.deductions.length > 0 ? (
                <div className="border-t border-borderSubtle pt-2.5">
                  <button
                    type="button"
                    onClick={() =>
                      setEditing({
                        deduction: job.deductions[0],
                        filename: job.filename,
                        printerId: job.printer_id,
                      })
                    }
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-borderSubtle bg-surfaceElevated px-3 py-2 text-xs font-medium text-slate-200 hover:border-slate-500"
                  >
                    <RefreshCw className="h-3 w-3" />
                    Reassign / Adjust
                  </button>
                </div>
              ) : null}
            </div>
          ))
        )}
      </div>

      {/* Desktop Ledger Table */}
      <div className="hidden overflow-hidden rounded-2xl border border-borderSubtle bg-surface md:block">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-borderSubtle bg-canvas/50 text-xs text-slate-400">
              <tr>
                <th className="px-5 py-3.5 font-medium">Model</th>
                <th className="px-4 py-3.5 font-medium">Status</th>
                <th className="px-4 py-3.5 font-medium">Filaments Deducted</th>
                <th className="px-4 py-3.5 font-medium">Source</th>
                <th className="px-5 py-3.5 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-borderSubtle">
              {initialLoading ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-xs text-slate-400">
                    Loading print history…
                  </td>
                </tr>
              ) : jobs.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-xs text-slate-400">
                    No prints recorded yet. Completed and canceled jobs will appear here automatically.
                  </td>
                </tr>
              ) : (
                jobs.map((job) => (
                  <tr key={job.id} className="hover:bg-surfaceElevated/40">
                    <td className="px-5 py-4">
                      <div className="flex items-center gap-3">
                        <div className="flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-borderSubtle bg-canvas">
                          {job.thumbnail_base64 ? (
                            <img src={job.thumbnail_base64} alt="" className="h-full w-full object-contain" />
                          ) : (
                            <Box className="h-5 w-5 text-slate-500" />
                          )}
                        </div>
                        <div className="min-w-0">
                          <p className="truncate font-mono text-xs font-semibold text-slate-100">
                            {job.filename}
                          </p>
                          <p className="mt-0.5 text-[11px] text-slate-400">
                            {new Date(job.started_at).toLocaleString()} · {job.printer_name}
                          </p>
                        </div>
                      </div>
                    </td>

                    <td className="px-4 py-4">{statusBadge(job)}</td>

                    <td className="px-4 py-4">
                      <div className="flex flex-wrap items-center gap-2">
                        {job.deductions.map((d, idx) => (
                          <React.Fragment key={d.id}>
                            {d.is_auto_refill_part && idx > 0 ? (
                              <ArrowRight className="h-3.5 w-3.5 text-cyan-400" />
                            ) : null}
                            <button
                              type="button"
                              onClick={() =>
                                setEditing({ deduction: d, filename: job.filename, printerId: job.printer_id })
                              }
                              title={
                                job.status === "printing"
                                  ? "Currently printing — will deduct automatically upon completion"
                                  : d.error_message || "Click to reassign spool or adjust weight"
                              }
                              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-xs transition ${
                                job.status === "printing"
                                  ? "border-blue-500/40 bg-blue-500/10 text-blue-200 hover:bg-blue-500/20"
                                  : d.status === "pending_confirmation"
                                  ? "border-amber-500/50 bg-amber-500/10 text-amber-200 hover:bg-amber-500/20"
                                  : d.status === "adjusted"
                                  ? "border-cyan-500/40 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20"
                                  : "border-borderSubtle bg-canvas text-slate-200 hover:border-slate-500"
                              }`}
                            >
                              <span
                                className="h-2.5 w-2.5 rounded-full ring-1 ring-white/20"
                                style={{ backgroundColor: d.color_hex_snapshot }}
                              />
                                <span>
                                  {d.spoolman_spool_id
                                    ? `#${d.spoolman_spool_id}`
                                    : resolveDeductionSlotLabel(
                                        d,
                                        printers.find((p) => p.id === job.printer_id)
                                      )}{" "}
                                  {d.material_snapshot} -{d.deducted_grams.toFixed(1)}g
                                </span>
                            </button>
                          </React.Fragment>
                        ))}
                      </div>
                    </td>

                    <td className="px-4 py-4">
                      <div className="flex flex-col items-start gap-1.5">
                        <span className="rounded-md border border-borderSubtle bg-canvas px-2 py-1 font-mono text-[11px] text-slate-300">
                          {job.metadata_source}
                        </span>
                        {job.status !== "completed" ? (
                          <TrackingModeBadge mode={job.tracking_mode} />
                        ) : null}
                      </div>
                    </td>

                    <td className="px-5 py-4 text-right">
                      {job.deductions.length > 0 ? (
                        <button
                          type="button"
                          onClick={() =>
                            setEditing({
                              deduction: job.deductions[0],
                              filename: job.filename,
                              printerId: job.printer_id,
                            })
                          }
                          className="inline-flex items-center gap-1.5 rounded-xl border border-borderSubtle bg-surfaceElevated px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-500"
                        >
                          <RefreshCw className="h-3 w-3" />
                          Reassign / Adjust
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {editing ? (
        <ReassignModal
          deduction={editing.deduction}
          filename={editing.filename}
          printerId={editing.printerId}
          printers={printers}
          onClose={() => setEditing(null)}
          onUpdated={() => {
            loadData(false);
            onHistoryChanged();
          }}
        />
      ) : null}
    </div>
  );
};
