import type {
  AmsSlot,
  AppSettings,
  BambuCloudDevice,
  BambuCloudLoginResponse,
  BambuCloudStatus,
  FilamentDeduction,
  HistoryKpis,
  Printer,
  PrintJob,
  SpoolmanSpool,
  SpoolRecommendation,
  WeightPreview,
} from "../types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = body.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  // Health / Version
  getHealth: () => request<{ status: string; service: string; version: string }>("/api/health"),

  // Printers & Slots
  listPrinters: () => request<Printer[]>("/api/printers"),
  createPrinter: (data: {
    name: string;
    model: string;
    connection_mode?: "lan" | "cloud";
    ip_address?: string;
    serial_number: string;
    access_code?: string;
  }) => request<Printer>("/api/printers", { method: "POST", body: JSON.stringify(data) }),
  deletePrinter: (id: number) => request<void>(`/api/printers/${id}`, { method: "DELETE" }),
  testPrinter: (id: number) =>
    request<{ reachable: boolean; mqtt_tls_ok: boolean; detail: string }>(
      `/api/printers/${id}/test-connection`,
      { method: "POST" }
    ),
  assignSlot: (printerId: number, slotId: number, spoolmanSpoolId: number | null, saveRfidTag = true) =>
    request<AmsSlot>(`/api/printers/${printerId}/slots/${slotId}/assign`, {
      method: "PUT",
      body: JSON.stringify({ spoolman_spool_id: spoolmanSpoolId, save_rfid_tag: saveRfidTag }),
    }),
  seedDemoPrinter: () => request<Printer>("/api/printers/demo/seed", { method: "POST" }),

  // Swaps & Smart Recommendations
  getRecommendations: (slotId: number) =>
    request<SpoolRecommendation[]>(`/api/swaps/slot/${slotId}/recommendations`),

  // History, Active Print & Retroactive Reassignment
  getActivePrint: (printerId?: number) =>
    request<PrintJob | null>(printerId ? `/api/history/active?printer_id=${printerId}` : "/api/history/active"),
  listHistory: (days = 30, printerId?: number) => {
    const params = new URLSearchParams({ days: String(days) });
    if (printerId) params.set("printer_id", String(printerId));
    return request<PrintJob[]>(`/api/history?${params.toString()}`);
  },
  getKpis: (days = 30, printerId?: number) => {
    const params = new URLSearchParams({ days: String(days) });
    if (printerId) params.set("printer_id", String(printerId));
    return request<HistoryKpis>(`/api/history/kpis?${params.toString()}`);
  },
  previewWeight: (deductionId: number, newSpoolId: number) =>
    request<WeightPreview>(
      `/api/history/deductions/${deductionId}/preview-weight?new_spoolman_spool_id=${newSpoolId}`
    ),
  reassignDeduction: (
    deductionId: number,
    payload: {
      new_spoolman_spool_id: number;
      overflow_spoolman_spool_id?: number | null;
      override_grams?: number | null;
      use_density_recalculation: boolean;
      also_update_live_slot: boolean;
      note: string;
    }
  ) =>
    request<FilamentDeduction>(`/api/history/deductions/${deductionId}/reassign`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Spoolman
  listSpools: () => request<SpoolmanSpool[]>("/api/spoolman/spools"),
  listFilaments: () => request<Array<Record<string, unknown>>>("/api/spoolman/filaments"),
  createSpool: (payload: {
    filament_id: number;
    initial_weight?: number;
    remaining_weight?: number;
    location?: string;
    bambu_tray_uuid?: string;
  }) => request<Record<string, unknown>>("/api/spoolman/spools", { method: "POST", body: JSON.stringify(payload) }),

  // Settings
  getSettings: () => request<AppSettings>("/api/settings"),
  updateSettings: (payload: { spoolman_url?: string; swap_policy?: "hold" | "auto_match" }) =>
    request<AppSettings>("/api/settings", { method: "PATCH", body: JSON.stringify(payload) }),

  // Bambu Cloud
  getBambuCloudStatus: () => request<BambuCloudStatus>("/api/bambu-cloud/status"),
  bambuCloudLogin: (payload: { email: string; password: string; region: "global" | "cn" }) =>
    request<BambuCloudLoginResponse>("/api/bambu-cloud/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  bambuCloudVerify: (payload: {
    email: string;
    code: string;
    region: "global" | "cn";
    tfa_key?: string | null;
  }) =>
    request<BambuCloudLoginResponse>("/api/bambu-cloud/verify", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  bambuCloudLogout: () => request<BambuCloudStatus>("/api/bambu-cloud/logout", { method: "POST" }),
  updateBambuCloudUid: (uid: string) =>
    request<BambuCloudStatus>("/api/bambu-cloud/uid", {
      method: "PATCH",
      body: JSON.stringify({ uid }),
    }),
  listBambuCloudDevices: () => request<BambuCloudDevice[]>("/api/bambu-cloud/devices"),
  importBambuCloudDevices: (serialNumbers: string[] = []) =>
    request<Printer[]>("/api/bambu-cloud/import", {
      method: "POST",
      body: JSON.stringify({ serial_numbers: serialNumbers }),
    }),
};

export function createWebSocketUrl(): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws`;
}
