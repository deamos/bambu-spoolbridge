import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Cloud,
  CloudOff,
  Download,
  KeyRound,
  LogOut,
  RefreshCw,
  Save,
  ShieldCheck,
} from "lucide-react";
import { api } from "../lib/api";
import type { AppSettings, BambuCloudDevice, BambuCloudStatus } from "../types";

interface SettingsPageProps {
  settings: AppSettings | null;
  onUpdated: (s: AppSettings) => void;
  onPrintersChanged?: () => void;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({
  settings,
  onUpdated,
  onPrintersChanged,
}) => {
  const [spoolmanUrl, setSpoolmanUrl] = useState(settings?.spoolman_url || "");
  const [swapPolicy, setSwapPolicy] = useState<"hold" | "auto_match">(settings?.swap_policy || "hold");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [error, setError] = useState("");

  // Bambu Cloud state
  const [cloudStatus, setCloudStatus] = useState<BambuCloudStatus | null>(null);
  const [cloudRegion, setCloudRegion] = useState<"global" | "cn">("global");
  const [cloudEmail, setCloudEmail] = useState("");
  const [cloudPassword, setCloudPassword] = useState("");
  const [verifyStep, setVerifyStep] = useState<"none" | "email_code" | "tfa">("none");
  const [verifyCode, setVerifyCode] = useState("");
  const [tfaKey, setTfaKey] = useState<string | null>(null);
  const [cloudBusy, setCloudBusy] = useState(false);
  const [cloudMsg, setCloudMsg] = useState("");
  const [cloudError, setCloudError] = useState("");
  const [cloudDevices, setCloudDevices] = useState<BambuCloudDevice[]>([]);
  const [loadingDevices, setLoadingDevices] = useState(false);
  const [importingSerial, setImportingSerial] = useState<string | null>(null);
  const [manualUid, setManualUid] = useState("");

  useEffect(() => {
    if (settings) {
      setSpoolmanUrl(settings.spoolman_url);
      setSwapPolicy(settings.swap_policy);
    }
  }, [settings]);

  const loadCloudStatus = async () => {
    try {
      const status = await api.getBambuCloudStatus();
      setCloudStatus(status);
      setCloudRegion(status.region);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    loadCloudStatus();
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    setSavedMsg("");
    try {
      const updated = await api.updateSettings({
        spoolman_url: spoolmanUrl,
        swap_policy: swapPolicy,
      });
      onUpdated(updated);
      setSavedMsg(
        updated.spoolman_connected
          ? `Saved & connected to Spoolman v${updated.spoolman_version}`
          : "Settings saved (Spoolman unreachable — verify URL)"
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  const handleCloudLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setCloudBusy(true);
    setCloudError("");
    setCloudMsg("");
    try {
      const res = await api.bambuCloudLogin({
        email: cloudEmail,
        password: cloudPassword,
        region: cloudRegion,
      });
      if (res.status === "success" && res.account) {
        setCloudStatus(res.account);
        setCloudPassword("");
        setVerifyStep("none");
        setCloudMsg("Signed in to Bambu Cloud! You can now discover and import your printers.");
      } else if (res.status === "needs_verification_code") {
        setVerifyStep("email_code");
        setCloudMsg(res.detail || "Verification code sent to your email.");
      } else if (res.status === "needs_tfa") {
        setVerifyStep("tfa");
        setTfaKey(res.tfa_key || null);
        setCloudMsg(res.detail || "Enter your 2FA authenticator code.");
      } else {
        setCloudError(res.detail || "Failed to sign in to Bambu Cloud");
      }
    } catch (err) {
      setCloudError(err instanceof Error ? err.message : "Failed to sign in to Bambu Cloud");
    } finally {
      setCloudBusy(false);
    }
  };

  const handleCloudVerify = async (e: React.FormEvent) => {
    e.preventDefault();
    setCloudBusy(true);
    setCloudError("");
    setCloudMsg("");
    try {
      const res = await api.bambuCloudVerify({
        email: cloudEmail,
        code: verifyCode,
        region: cloudRegion,
        tfa_key: tfaKey,
      });
      if (res.status === "success" && res.account) {
        setCloudStatus(res.account);
        setCloudPassword("");
        setVerifyCode("");
        setVerifyStep("none");
        setTfaKey(null);
        setCloudMsg("Signed in to Bambu Cloud! You can now discover and import your printers.");
      } else {
        setCloudError(res.detail || "Invalid verification code");
      }
    } catch (err) {
      setCloudError(err instanceof Error ? err.message : "Verification failed");
    } finally {
      setCloudBusy(false);
    }
  };

  const handleCloudLogout = async () => {
    setCloudBusy(true);
    setCloudError("");
    setCloudMsg("");
    try {
      const status = await api.bambuCloudLogout();
      setCloudStatus(status);
      setCloudDevices([]);
      setCloudMsg("Signed out of Bambu Cloud.");
    } catch (err) {
      setCloudError(err instanceof Error ? err.message : "Sign out failed");
    } finally {
      setCloudBusy(false);
    }
  };

  const handleDiscoverDevices = async () => {
    setLoadingDevices(true);
    setCloudError("");
    try {
      const devices = await api.listBambuCloudDevices();
      setCloudDevices(devices);
      if (devices.length === 0) {
        setCloudMsg("No printers found on this Bambu Cloud account.");
      }
    } catch (err) {
      setCloudError(err instanceof Error ? err.message : "Failed to list Bambu Cloud printers");
    } finally {
      setLoadingDevices(false);
    }
  };

  const handleSaveManualUid = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!manualUid.trim()) return;
    setCloudBusy(true);
    setCloudError("");
    setCloudMsg("");
    try {
      const updated = await api.updateBambuCloudUid(manualUid.trim());
      setCloudStatus(updated);
      setManualUid("");
      setCloudMsg(`Saved Bambu UID (u_${updated.uid}) and restarted Cloud MQTT connections.`);
    } catch (err) {
      setCloudError(err instanceof Error ? err.message : "Failed to save Bambu UID");
    } finally {
      setCloudBusy(false);
    }
  };

  const handleImportDevice = async (serialNumber: string) => {
    setImportingSerial(serialNumber);
    setCloudError("");
    try {
      await api.importBambuCloudDevices([serialNumber]);
      setCloudMsg(`Imported printer ${serialNumber} in Bambu Cloud mode.`);
      await handleDiscoverDevices();
      onPrintersChanged?.();
    } catch (err) {
      setCloudError(err instanceof Error ? err.message : "Failed to import printer");
    } finally {
      setImportingSerial(null);
    }
  };

  return (
    <div className="max-w-2xl space-y-4 p-4 sm:space-y-6 sm:p-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Settings</h1>
        <p className="mt-0.5 text-xs text-slate-400">
          Configure your Spoolman server, Bambu Cloud account, and spool swap safety behavior.
        </p>
      </div>

      {/* Spoolman & Swap Policy Card */}
      <form onSubmit={handleSave} className="space-y-5 rounded-2xl border border-borderSubtle bg-surface p-4 sm:space-y-6 sm:p-6">
        <div>
          <label className="block text-sm font-medium text-slate-200">Spoolman Server URL</label>
          <input
            type="url"
            value={spoolmanUrl}
            onChange={(e) => setSpoolmanUrl(e.target.value)}
            placeholder="http://192.168.1.100:7912"
            className="mt-2 w-full rounded-xl border border-borderSubtle bg-canvas px-3.5 py-2.5 font-mono text-sm text-slate-100 outline-none focus:border-bambu"
          />
          <p className="mt-1.5 text-xs text-slate-500">
            Bambu SpoolBridge automatically registers a custom <code className="text-slate-300">bambu_tray_uuid</code> extra field in Spoolman to auto-recognize Bambu RFID spools across any slot.
          </p>
        </div>

        <div className="border-t border-borderSubtle pt-5">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-200">
            <ShieldCheck className="h-4 w-4 text-bambu" />
            Unverified Spool Swap Policy
          </div>
          <p className="mt-1 text-xs text-slate-400">
            What should happen if a print finishes using an AMS slot where a non-RFID spool swap was detected before you confirmed the new roll?
          </p>
          <div className="mt-3 space-y-2.5">
            <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-borderSubtle bg-canvas/60 p-3.5">
              <input
                type="radio"
                name="swapPolicy"
                checked={swapPolicy === "hold"}
                onChange={() => setSwapPolicy("hold")}
                className="mt-0.5 accent-bambu"
              />
              <div>
                <p className="text-sm font-medium text-slate-100">
                  Hold in Pending Confirmation Queue (Recommended)
                </p>
                <p className="text-xs text-slate-400">
                  Never deduct from an unverified roll automatically. Prompts you in Print History to pick the right Spoolman spool with one click.
                </p>
              </div>
            </label>

            <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-borderSubtle bg-canvas/60 p-3.5">
              <input
                type="radio"
                name="swapPolicy"
                checked={swapPolicy === "auto_match"}
                onChange={() => setSwapPolicy("auto_match")}
                className="mt-0.5 accent-bambu"
              />
              <div>
                <p className="text-sm font-medium text-slate-100">
                  Auto-Match Closest Color &amp; Material
                </p>
                <p className="text-xs text-slate-400">
                  Automatically deduct from the top CIE Delta-E color + material match in Spoolman. You can still fix any job retroactively via Reassign / Adjust.
                </p>
              </div>
            </label>
          </div>
        </div>

        {savedMsg ? (
          <div className="flex items-center gap-2 rounded-xl border border-bambu/40 bg-bambu/10 px-3.5 py-2.5 text-xs text-emerald-300">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            {savedMsg}
          </div>
        ) : null}

        {error ? (
          <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-300">
            {error}
          </div>
        ) : null}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-xl bg-bambu px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-bambuHover disabled:opacity-50"
          >
            <Save className="h-4 w-4" />
            {saving ? "Saving..." : "Save Settings"}
          </button>
        </div>
      </form>

      {/* Bambu Cloud Account Card */}
      <div className="space-y-5 rounded-2xl border border-borderSubtle bg-surface p-4 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
              <Cloud className="h-4 w-4 text-sky-400" />
              Bambu Cloud Account
            </div>
            <p className="mt-1 text-xs text-slate-400">
              Connect without enabling LAN-Only mode. Streams real-time AMS telemetry over Bambu Cloud MQTT and fetches cloud print task weights &amp; thumbnails.
            </p>
          </div>
          <span
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
              cloudStatus?.connected
                ? "bg-bambu/15 text-emerald-300"
                : "bg-slate-800 text-slate-400"
            }`}
          >
            {cloudStatus?.connected ? <Cloud className="h-3.5 w-3.5" /> : <CloudOff className="h-3.5 w-3.5" />}
            {cloudStatus?.connected ? "Connected" : "Not Connected"}
          </span>
        </div>

        {cloudStatus?.connected ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-borderSubtle bg-canvas/60 p-4 text-xs">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <span className="text-slate-500">Account:</span>{" "}
                  <span className="font-medium text-slate-200">{cloudStatus.email}</span>
                </div>
                <div>
                  <span className="text-slate-500">MQTT User:</span>{" "}
                  <span className="font-mono text-slate-200">
                    {cloudStatus.uid ? `u_${cloudStatus.uid}` : "Not detected yet"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Region:</span>{" "}
                  <span className="font-medium text-slate-200">
                    {cloudStatus.region === "cn" ? "China (api.bambulab.cn)" : "Global / US (api.bambulab.com)"}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Broker:</span>{" "}
                  <span className="font-mono text-slate-200">{cloudStatus.mqtt_host}:8883</span>
                </div>
              </div>
            </div>

            {!cloudStatus.uid ? (
              <form
                onSubmit={handleSaveManualUid}
                className="space-y-2.5 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-200"
              >
                <p>
                  Signed in, but your numeric Bambu User ID (UID) could not be auto-detected for Cloud MQTT. Enter your numeric UID (or <code className="text-amber-100">u_...</code>) below:
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    required
                    value={manualUid}
                    onChange={(e) => setManualUid(e.target.value)}
                    placeholder="e.g. 1234567890"
                    className="min-w-[180px] flex-1 rounded-lg border border-amber-500/40 bg-canvas px-3 py-1.5 font-mono text-xs text-slate-100 outline-none focus:border-bambu"
                  />
                  <button
                    type="submit"
                    disabled={cloudBusy}
                    className="rounded-lg bg-bambu px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-bambuHover disabled:opacity-50"
                  >
                    Save UID
                  </button>
                  <button
                    type="button"
                    onClick={loadCloudStatus}
                    className="rounded-lg border border-amber-400/40 px-3 py-1.5 text-xs font-medium text-amber-100 hover:bg-amber-500/20"
                  >
                    Retry Auto-Detect
                  </button>
                </div>
              </form>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <button
                type="button"
                onClick={handleDiscoverDevices}
                disabled={loadingDevices}
                className="inline-flex items-center gap-2 rounded-xl bg-sky-500/20 px-3.5 py-2 text-xs font-semibold text-sky-300 hover:bg-sky-500/30 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingDevices ? "animate-spin" : ""}`} />
                {loadingDevices ? "Fetching Printers..." : "Discover Cloud Printers"}
              </button>
              <button
                type="button"
                onClick={handleCloudLogout}
                disabled={cloudBusy}
                className="inline-flex items-center gap-1.5 rounded-xl border border-red-500/30 px-3.5 py-2 text-xs font-medium text-red-300 hover:bg-red-500/10 disabled:opacity-50"
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </button>
            </div>

            {cloudDevices.length > 0 ? (
              <div className="space-y-2 border-t border-borderSubtle pt-4">
                <p className="text-xs font-medium text-slate-300">
                  Bound Printers ({cloudDevices.length})
                </p>
                {cloudDevices.map((dev) => (
                  <div
                    key={dev.serial_number}
                    className="flex items-center justify-between gap-3 rounded-xl border border-borderSubtle bg-canvas/70 px-3.5 py-2.5"
                  >
                    <div>
                      <p className="text-sm font-medium text-slate-100">{dev.name}</p>
                      <p className="font-mono text-[11px] text-slate-400">
                        {dev.model} · SN {dev.serial_number} · {dev.online ? "Online" : "Offline"}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={importingSerial === dev.serial_number}
                      onClick={() => handleImportDevice(dev.serial_number)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-bambu px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-bambuHover disabled:opacity-50"
                    >
                      <Download className="h-3.5 w-3.5" />
                      {importingSerial === dev.serial_number
                        ? "Importing..."
                        : dev.already_added
                        ? "Switch to Cloud"
                        : "Import"}
                    </button>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ) : verifyStep !== "none" ? (
          <form onSubmit={handleCloudVerify} className="space-y-4">
            <div className="flex items-center gap-2 text-xs font-medium text-sky-300">
              <KeyRound className="h-4 w-4" />
              {verifyStep === "tfa"
                ? "Enter your 2FA authenticator code"
                : `Enter the 6-digit verification code sent to ${cloudEmail}`}
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-300">Verification Code</label>
              <input
                required
                value={verifyCode}
                onChange={(e) => setVerifyCode(e.target.value)}
                placeholder="123456"
                className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3.5 py-2.5 font-mono text-sm tracking-widest text-slate-100 outline-none focus:border-bambu"
              />
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setVerifyStep("none");
                  setVerifyCode("");
                  setTfaKey(null);
                  setCloudError("");
                }}
                className="rounded-xl border border-borderSubtle px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-surfaceElevated"
              >
                Back
              </button>
              <button
                type="submit"
                disabled={cloudBusy}
                className="inline-flex items-center gap-2 rounded-xl bg-bambu px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-bambuHover disabled:opacity-50"
              >
                {cloudBusy ? "Verifying..." : "Verify & Sign In"}
              </button>
            </div>
          </form>
        ) : (
          <form onSubmit={handleCloudLogin} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-300">Bambu Cloud Region</label>
              <select
                value={cloudRegion}
                onChange={(e) => setCloudRegion(e.target.value as "global" | "cn")}
                className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3.5 py-2.5 text-sm text-slate-100 outline-none focus:border-bambu"
              >
                <option value="global">Global / North America / Europe (api.bambulab.com)</option>
                <option value="cn">China (api.bambulab.cn)</option>
              </select>
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-medium text-slate-300">Bambu Lab Email</label>
                <input
                  required
                  type="email"
                  value={cloudEmail}
                  onChange={(e) => setCloudEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3.5 py-2.5 text-sm text-slate-100 outline-none focus:border-bambu"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-300">Password</label>
                <input
                  required
                  type="password"
                  value={cloudPassword}
                  onChange={(e) => setCloudPassword(e.target.value)}
                  placeholder="••••••••"
                  className="mt-1.5 w-full rounded-xl border border-borderSubtle bg-canvas px-3.5 py-2.5 text-sm text-slate-100 outline-none focus:border-bambu"
                />
              </div>
            </div>
            <p className="text-[11px] text-slate-500">
              Your password is only sent once to Bambu Lab to obtain an encrypted access token; it is never stored.
            </p>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={cloudBusy}
                className="inline-flex items-center gap-2 rounded-xl bg-bambu px-4 py-2.5 text-xs font-semibold text-slate-950 hover:bg-bambuHover disabled:opacity-50"
              >
                <Cloud className="h-4 w-4" />
                {cloudBusy ? "Signing In..." : "Sign In to Bambu Cloud"}
              </button>
            </div>
          </form>
        )}

        {cloudMsg ? (
          <div className="flex items-center gap-2 rounded-xl border border-bambu/40 bg-bambu/10 px-3.5 py-2.5 text-xs text-emerald-300">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            {cloudMsg}
          </div>
        ) : null}

        {cloudError ? (
          <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-300">
            {cloudError}
          </div>
        ) : null}
      </div>
    </div>
  );
};
