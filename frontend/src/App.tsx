import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AddPrinterModal } from "./components/AddPrinterModal";
import { Header } from "./components/Header";
import { Sidebar, type NavTab } from "./components/Sidebar";
import { SwapModal } from "./components/SwapModal";
import { api, createWebSocketUrl } from "./lib/api";
import { DashboardPage } from "./pages/DashboardPage";
import { HistoryPage } from "./pages/HistoryPage";
import { InventoryPage } from "./pages/InventoryPage";
import { PrintersPage } from "./pages/PrintersPage";
import { SettingsPage } from "./pages/SettingsPage";
import type { AmsSlot, AppSettings, Printer, PrintJob } from "./types";

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<NavTab>("dashboard");
  const [viewMode, setViewMode] = useState<"grouped" | "compact">("grouped");
  const [printers, setPrinters] = useState<Printer[]>([]);
  const [selectedPrinterId, setSelectedPrinterId] = useState<number | null>(null);
  const [activeJob, setActiveJob] = useState<PrintJob | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [appVersion, setAppVersion] = useState("");
  const [pendingCount, setPendingCount] = useState(0);
  const [refreshToken, setRefreshToken] = useState(0);

  const [selectedSlot, setSelectedSlot] = useState<AmsSlot | null>(null);
  const [showAddPrinter, setShowAddPrinter] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const loadAllInFlightRef = useRef(false);
  const loadAllQueuedRef = useRef(false);

  const loadAll = useCallback(async () => {
    if (loadAllInFlightRef.current) {
      loadAllQueuedRef.current = true;
      return;
    }
    loadAllInFlightRef.current = true;
    try {
      const [printerList, appSettings, kpis] = await Promise.all([
        api.listPrinters(),
        api.getSettings(),
        api.getKpis(30),
      ]);
      setPrinters(printerList);
      setSettings(appSettings);
      setPendingCount(kpis.pending_confirmations);

      const targetId =
        selectedPrinterId && printerList.some((p) => p.id === selectedPrinterId)
          ? selectedPrinterId
          : printerList[0]?.id ?? null;
      setSelectedPrinterId(targetId);

      if (targetId) {
        const job = await api.getActivePrint(targetId);
        setActiveJob(job);
      } else {
        setActiveJob(null);
      }
    } catch {
      // Ignore transient startup errors
    } finally {
      loadAllInFlightRef.current = false;
      if (loadAllQueuedRef.current) {
        loadAllQueuedRef.current = false;
        void loadAll();
      }
    }
  }, [selectedPrinterId]);

  const loadAllRef = useRef(loadAll);
  useEffect(() => {
    loadAllRef.current = loadAll;
  }, [loadAll]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    api
      .getHealth()
      .then((h) => setAppVersion(h.version))
      .catch(() => {});
  }, []);

  // Live WebSocket stream for instant AMS slot & print progress updates (throttled to avoid API storms)
  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let throttleTimer: number | null = null;
    let lastRefreshAt = 0;
    let active = true;

    const scheduleRefresh = (immediate: boolean, bumpHistory: boolean) => {
      if (bumpHistory) {
        setRefreshToken((n) => n + 1);
      }
      const now = Date.now();
      const elapsed = now - lastRefreshAt;
      if (immediate || elapsed >= 1000) {
        if (throttleTimer) {
          window.clearTimeout(throttleTimer);
          throttleTimer = null;
        }
        lastRefreshAt = now;
        void loadAllRef.current();
      } else if (!throttleTimer) {
        throttleTimer = window.setTimeout(() => {
          throttleTimer = null;
          lastRefreshAt = Date.now();
          void loadAllRef.current();
        }, 1000 - elapsed);
      }
    };

    const connect = () => {
      if (!active) return;
      try {
        ws = new WebSocket(createWebSocketUrl());
        ws.onmessage = (event) => {
          let eventType = "telemetry_update";
          try {
            const parsed = JSON.parse(String(event.data || "{}"));
            if (parsed && typeof parsed.type === "string") {
              eventType = parsed.type;
            }
          } catch {
            // Fall back to throttled refresh
          }
          const isTelemetryOnly = eventType === "telemetry_update";
          scheduleRefresh(!isTelemetryOnly, !isTelemetryOnly);
        };
        ws.onclose = () => {
          if (active) reconnectTimer = window.setTimeout(connect, 4000);
        };
      } catch {
        if (active) reconnectTimer = window.setTimeout(connect, 4000);
      }
    };

    connect();
    return () => {
      active = false;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (throttleTimer) window.clearTimeout(throttleTimer);
      ws?.close();
    };
  }, []);

  const currentPrinter = useMemo(
    () => printers.find((p) => p.id === selectedPrinterId) || printers[0] || null,
    [printers, selectedPrinterId]
  );

  const openSwapCount = useMemo(
    () =>
      printers.reduce(
        (acc, p) =>
          acc +
          p.ams_units.reduce(
            (uAcc, u) => uAcc + u.slots.filter((s) => s.mapping_status === "swap_detected").length,
            0
          ),
        0
      ),
    [printers]
  );

  const handleSeedDemo = async () => {
    const demo = await api.seedDemoPrinter();
    setSelectedPrinterId(demo.id);
    await loadAll();
  };

  return (
    <div className="flex h-screen supports-[height:100dvh]:h-dvh overflow-hidden bg-canvas text-slate-100">
      <Sidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        openSwapCount={openSwapCount}
        pendingCount={pendingCount}
        appVersion={appVersion}
        mobileOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
      />

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <Header
          printers={printers}
          selectedPrinterId={selectedPrinterId}
          onSelectPrinter={(id) => {
            setSelectedPrinterId(id);
            api.getActivePrint(id).then(setActiveJob).catch(() => setActiveJob(null));
          }}
          settings={settings}
          viewMode={viewMode}
          onChangeViewMode={setViewMode}
          onOpenAddPrinter={() => setShowAddPrinter(true)}
          showViewToggle={activeTab === "dashboard"}
          onOpenMobileNav={() => setMobileNavOpen(true)}
          mobileAlertCount={openSwapCount + pendingCount}
        />

        <main className="flex-1 overflow-y-auto">
          {activeTab === "dashboard" ? (
            <DashboardPage
              printer={currentPrinter}
              activeJob={activeJob}
              viewMode={viewMode}
              onSelectSlot={setSelectedSlot}
              onOpenAddPrinter={() => setShowAddPrinter(true)}
              onSeedDemo={handleSeedDemo}
            />
          ) : null}

          {activeTab === "printers" ? (
            <PrintersPage
              printers={printers}
              onRefresh={loadAll}
              onOpenAddPrinter={() => setShowAddPrinter(true)}
              onSeedDemo={handleSeedDemo}
            />
          ) : null}

          {activeTab === "history" ? (
            <HistoryPage
              printers={printers}
              refreshToken={refreshToken}
              onHistoryChanged={() => {
                loadAll();
                setRefreshToken((n) => n + 1);
              }}
            />
          ) : null}

          {activeTab === "inventory" ? <InventoryPage printers={printers} /> : null}

          {activeTab === "settings" ? (
            <SettingsPage settings={settings} onUpdated={setSettings} onPrintersChanged={loadAll} />
          ) : null}
        </main>
      </div>

      {selectedSlot ? (
        <SwapModal
          slot={selectedSlot}
          onClose={() => setSelectedSlot(null)}
          onLinked={() => {
            loadAll();
            setRefreshToken((n) => n + 1);
          }}
        />
      ) : null}

      {showAddPrinter ? (
        <AddPrinterModal
          onClose={() => setShowAddPrinter(false)}
          onCreated={(id) => {
            setSelectedPrinterId(id);
            loadAll();
          }}
        />
      ) : null}
    </div>
  );
};

export default App;
