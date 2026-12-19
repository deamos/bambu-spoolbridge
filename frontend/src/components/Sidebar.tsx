import React, { useState } from "react";
import { Disc3, Github, History, LayoutDashboard, Printer, Settings, X } from "lucide-react";

const HIDE_SUPPORT_KEY = "bambu_spoolbridge_hide_support";

export type NavTab = "dashboard" | "printers" | "history" | "inventory" | "settings";

interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  openSwapCount: number;
  pendingCount: number;
  appVersion?: string;
  mobileOpen?: boolean;
  onCloseMobile?: () => void;
}

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "printers", label: "Printers & AMS", icon: Printer },
  { id: "history", label: "Print History", icon: History },
  { id: "inventory", label: "Spoolman Inventory", icon: Disc3 },
];

export const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  onSelectTab,
  openSwapCount,
  pendingCount,
  appVersion,
  mobileOpen = false,
  onCloseMobile,
}) => {
  const [hideSupport, setHideSupport] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(HIDE_SUPPORT_KEY) === "true";
    } catch {
      return false;
    }
  });

  const handleHideSupport = () => {
    setHideSupport(true);
    try {
      window.localStorage.setItem(HIDE_SUPPORT_KEY, "true");
    } catch {
      // Ignore storage errors
    }
  };

  const handleNavClick = (tab: NavTab) => {
    onSelectTab(tab);
    onCloseMobile?.();
  };

  return (
    <>
      {/* Mobile backdrop */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-30 bg-black/60 backdrop-blur-sm lg:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      ) : null}

      <aside
        className={`fixed inset-y-0 left-0 z-40 flex h-full w-64 shrink-0 flex-col border-r border-borderSubtle bg-[#0B0F14] transition-transform duration-200 ease-out lg:static lg:z-auto lg:w-60 lg:translate-x-0 ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Brand */}
        <div className="flex items-center justify-between gap-2 border-b border-borderSubtle px-4 py-4 lg:px-5">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-bambu/15 text-bambu ring-1 ring-bambu/40">
              <Disc3 className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold tracking-tight text-slate-100">Bambu SpoolBridge</p>
              <p className="truncate text-[11px] text-slate-400">Bambu Lab × Spoolman</p>
            </div>
          </div>
          {onCloseMobile ? (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close navigation menu"
              className="rounded-lg p-1.5 text-slate-400 hover:bg-surface hover:text-slate-100 lg:hidden"
            >
              <X className="h-5 w-5" />
            </button>
          ) : null}
        </div>

        {/* Main Nav */}
        <nav className="flex-1 space-y-1 overflow-y-auto p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleNavClick(item.id)}
              className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                active
                  ? "bg-bambu/15 text-emerald-300 ring-1 ring-bambu/30"
                  : "text-slate-400 hover:bg-surface hover:text-slate-200"
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon className="h-4 w-4" />
                {item.label}
              </span>
              {item.id === "dashboard" && openSwapCount > 0 ? (
                <span className="rounded-full bg-amber-500/20 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-300">
                  {openSwapCount}
                </span>
              ) : null}
              {item.id === "history" && pendingCount > 0 ? (
                <span className="rounded-full bg-amber-500/20 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-300">
                  {pendingCount}
                </span>
              ) : null}
            </button>
          );
        })}
      </nav>

      {/* Bottom Settings & Support */}
      <div className="border-t border-borderSubtle p-3">
        <button
          type="button"
          onClick={() => handleNavClick("settings")}
          className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium transition ${
            activeTab === "settings"
              ? "bg-bambu/15 text-emerald-300 ring-1 ring-bambu/30"
              : "text-slate-400 hover:bg-surface hover:text-slate-200"
          }`}
        >
          <Settings className="h-4 w-4" />
          Settings
        </button>
        {!hideSupport ? (
          <div className="mt-3 border-t border-borderSubtle pt-3">
            <div className="mb-2 flex items-center justify-between px-1">
              <p className="text-[11px] font-medium text-slate-400">Support Me</p>
              <button
                type="button"
                onClick={handleHideSupport}
                aria-label="Hide Support Me"
                title="Hide Support Me"
                className="rounded p-0.5 text-slate-500 transition hover:bg-surface hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <a
              href="https://www.buymeacoffee.com/deamos"
              target="_blank"
              rel="noopener noreferrer"
              className="block transition hover:opacity-90"
            >
              <img
                src="https://cdn.buymeacoffee.com/buttons/v2/arial-yellow.png"
                alt="Buy Me a Coffee"
                className="h-auto w-full max-w-[217px] rounded-lg"
              />
            </a>
          </div>
        ) : null}
        <div className="mt-2 flex items-center justify-between px-3 font-mono text-[10px] text-slate-500">
          {appVersion ? <span>v{appVersion}</span> : <span />}
          <a
            href="https://github.com/deamos/bambu-spoolbridge"
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-slate-500 transition hover:text-slate-300"
            title="View on GitHub"
          >
            <Github className="h-3 w-3" />
            <span>GitHub</span>
          </a>
        </div>
      </div>
      </aside>
    </>
  );
};
