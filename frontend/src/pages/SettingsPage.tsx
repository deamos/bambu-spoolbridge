import React, { useEffect, useState } from "react";
import { CheckCircle2, Save, ShieldCheck } from "lucide-react";
import { api } from "../lib/api";
import type { AppSettings } from "../types";

interface SettingsPageProps {
  settings: AppSettings | null;
  onUpdated: (s: AppSettings) => void;
}

export const SettingsPage: React.FC<SettingsPageProps> = ({ settings, onUpdated }) => {
  const [spoolmanUrl, setSpoolmanUrl] = useState(settings?.spoolman_url || "");
  const [swapPolicy, setSwapPolicy] = useState<"hold" | "auto_match">(settings?.swap_policy || "hold");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (settings) {
      setSpoolmanUrl(settings.spoolman_url);
      setSwapPolicy(settings.swap_policy);
    }
  }, [settings]);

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

  return (
    <div className="max-w-2xl space-y-6 p-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Settings</h1>
        <p className="mt-0.5 text-xs text-slate-400">
          Configure your Spoolman server connection and spool swap safety behavior.
        </p>
      </div>

      <form onSubmit={handleSave} className="space-y-6 rounded-2xl border border-borderSubtle bg-surface p-6">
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
            <CheckCircle2 className="h-4 w-4" />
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
    </div>
  );
};
