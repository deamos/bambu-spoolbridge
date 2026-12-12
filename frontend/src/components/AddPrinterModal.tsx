import React, { useEffect, useState } from "react";
import { Cloud, Download, Network, RefreshCw, X } from "lucide-react";
import { api } from "../lib/api";
import type { BambuCloudDevice, BambuCloudStatus } from "../types";

interface AddPrinterModalProps {
  onClose: () => void;
  onCreated: (printerId: number) => void;
}

const MODELS = [
  "Bambu Lab X1-Carbon",
  "Bambu Lab X1E",
  "Bambu Lab P1S",
  "Bambu Lab P1P",
  "Bambu Lab A1",
  "Bambu Lab A1 Mini",
  "Bambu Lab H2D",
  "Bambu Lab H2S",
  "Bambu Lab H2C",
  "Bambu Lab H3C",
  "Other / Custom",
];

export const AddPrinterModal: React.FC<AddPrinterModalProps> = ({ onClose, onCreated }) => {
  const [connectionMode, setConnectionMode] = useState<"lan" | "cloud">("lan");
  const [name, setName] = useState("");
  const [model, setModel] = useState(MODELS[0]);
  const [customModel, setCustomModel] = useState("");
  const [ipAddress, setIpAddress] = useState("");
  const [serialNumber, setSerialNumber] = useState("");
  const [accessCode, setAccessCode] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  // Cloud discovery state
  const [cloudStatus, setCloudStatus] = useState<BambuCloudStatus | null>(null);
  const [cloudDevices, setCloudDevices] = useState<BambuCloudDevice[]>([]);
  const [loadingDevices, setLoadingDevices] = useState(false);
  const [importingSerial, setImportingSerial] = useState<string | null>(null);

  useEffect(() => {
    api
      .getBambuCloudStatus()
      .then((status) => {
        setCloudStatus(status);
        if (status.connected) {
          setConnectionMode("cloud");
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (connectionMode === "cloud" && cloudStatus?.connected && cloudDevices.length === 0) {
      setLoadingDevices(true);
      api
        .listBambuCloudDevices()
        .then(setCloudDevices)
        .catch(() => {})
        .finally(() => setLoadingDevices(false));
    }
  }, [connectionMode, cloudStatus?.connected]);

  const handleImportCloudDevice = async (dev: BambuCloudDevice) => {
    setImportingSerial(dev.serial_number);
    setError("");
    try {
      const imported = await api.importBambuCloudDevices([dev.serial_number]);
      if (imported.length > 0) {
        onCreated(imported[0].id);
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to import printer from Bambu Cloud");
    } finally {
      setImportingSerial(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    const resolvedModel =
      model === "Other / Custom" ? customModel.trim() || "Bambu Lab Printer" : model;
    try {
      const created = await api.createPrinter({
        name,
        model: resolvedModel,
        connection_mode: connectionMode,
        ip_address: ipAddress,
        serial_number: serialNumber,
        access_code: accessCode,
      });
      onCreated(created.id);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add printer");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-3 backdrop-blur-sm sm:p-4">
      <div className="flex max-h-[90dvh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-borderSubtle bg-surface shadow-2xl">
        <div className="flex shrink-0 items-center justify-between border-b border-borderSubtle px-4 py-3 sm:px-6 sm:py-4">
          <h2 className="text-base font-semibold text-slate-100">Add Bambu Lab Printer</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-surfaceElevated hover:text-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-6">
          {/* Connection Mode Toggle */}
          <div className="grid grid-cols-2 gap-2 rounded-xl border border-borderSubtle bg-canvas p-1">
            <button
              type="button"
              onClick={() => setConnectionMode("lan")}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition ${
                connectionMode === "lan"
                  ? "bg-surfaceElevated text-slate-100 shadow-sm"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Network className="h-3.5 w-3.5" />
              LAN Mode
            </button>
            <button
              type="button"
              onClick={() => setConnectionMode("cloud")}
              className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition ${
                connectionMode === "cloud"
                  ? "bg-sky-500/20 text-sky-300 shadow-sm"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Cloud className="h-3.5 w-3.5" />
              Bambu Cloud
            </button>
          </div>

          {/* Bambu Cloud Auto-Discovery Section */}
          {connectionMode === "cloud" ? (
            cloudStatus?.connected ? (
              <div className="space-y-2.5 rounded-xl border border-sky-500/30 bg-sky-500/5 p-3.5">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-medium text-sky-300">
                    Signed in as {cloudStatus.email}
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setLoadingDevices(true);
                      api
                        .listBambuCloudDevices()
                        .then(setCloudDevices)
                        .catch((err) => setError(err instanceof Error ? err.message : "Refresh failed"))
                        .finally(() => setLoadingDevices(false));
                    }}
                    className="inline-flex items-center gap-1 text-[11px] text-sky-300 hover:text-sky-200"
                  >
                    <RefreshCw className={`h-3 w-3 ${loadingDevices ? "animate-spin" : ""}`} />
                    Refresh
                  </button>
                </div>

                {loadingDevices ? (
                  <p className="text-xs text-slate-400">Loading bound printers from Bambu Cloud...</p>
                ) : cloudDevices.length > 0 ? (
                  <div className="space-y-2">
                    {cloudDevices.map((dev) => (
                      <div
                        key={dev.serial_number}
                        className="flex items-center justify-between gap-2 rounded-lg border border-borderSubtle bg-canvas/80 px-3 py-2"
                      >
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-slate-100">{dev.name}</p>
                          <p className="truncate font-mono text-[11px] text-slate-400">
                            {dev.model} · {dev.serial_number}
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={importingSerial === dev.serial_number}
                          onClick={() => handleImportCloudDevice(dev)}
                          className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-bambu px-2.5 py-1.5 text-[11px] font-semibold text-slate-950 hover:bg-bambuHover disabled:opacity-50"
                        >
                          <Download className="h-3 w-3" />
                          {importingSerial === dev.serial_number
                            ? "Adding..."
                            : dev.already_added
                            ? "Use Cloud"
                            : "Import"}
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">
                    No bound printers returned. You can still add one manually below.
                  </p>
                )}
              </div>
            ) : (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
                Sign in to your Bambu Cloud account under <strong>Settings → Bambu Cloud</strong> to discover printers automatically and stream Cloud MQTT telemetry.
              </div>
            )
          ) : null}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-slate-300">Printer Name</label>
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. X1C Workshop"
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 text-sm text-slate-100 outline-none focus:border-bambu"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300">Model</label>
                <select
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 text-sm text-slate-100 outline-none focus:border-bambu"
                >
                  {MODELS.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {model === "Other / Custom" ? (
              <div>
                <label className="block text-xs font-medium text-slate-300">Custom Model Name</label>
                <input
                  required
                  value={customModel}
                  onChange={(e) => setCustomModel(e.target.value)}
                  placeholder="e.g. Bambu Lab H3C Pro"
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 text-sm text-slate-100 outline-none focus:border-bambu"
                />
              </div>
            ) : null}

            <div>
              <label className="block text-xs font-medium text-slate-300">Printer Serial Number</label>
              <input
                required
                value={serialNumber}
                onChange={(e) => setSerialNumber(e.target.value)}
                placeholder="01P00A..."
                className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-bambu"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-slate-300">
                  LAN IP Address {connectionMode === "cloud" ? "(Optional)" : ""}
                </label>
                <input
                  required={connectionMode === "lan"}
                  value={ipAddress}
                  onChange={(e) => setIpAddress(e.target.value)}
                  placeholder={connectionMode === "cloud" ? "Optional for FTPS fallback" : "192.168.1.120"}
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-bambu"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300">
                  LAN Access Code {connectionMode === "cloud" ? "(Optional)" : ""}
                </label>
                <input
                  required={connectionMode === "lan"}
                  type="password"
                  value={accessCode}
                  onChange={(e) => setAccessCode(e.target.value)}
                  placeholder={connectionMode === "cloud" ? "Optional" : "8-char code"}
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-bambu"
                />
              </div>
            </div>

            <p className="text-[11px] text-slate-500">
              {connectionMode === "cloud"
                ? "Connects via Bambu Cloud MQTT (us.mqtt.bambulab.com / cn.mqtt.bambulab.com) without LAN-Only mode. All AMS units and cloud print weights are synced automatically."
                : "Found on the printer touchscreen under Settings → Network (LAN Mode) or Device Info. All connected AMS / AMS 2 Pro / AMS HT units and External Spools are auto-discovered over local MQTT."}
            </p>

            {error ? (
              <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {error}
              </div>
            ) : null}

            <div className="flex items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-borderSubtle px-4 py-2 text-xs font-medium text-slate-300 hover:bg-surfaceElevated"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="rounded-xl bg-bambu px-4 py-2 text-xs font-semibold text-slate-950 transition hover:bg-bambuHover disabled:opacity-50"
              >
                {saving ? "Connecting..." : "Save & Connect"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
};
