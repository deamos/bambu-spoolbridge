export interface AmsSlot {
  id: number;
  printer_id: number;
  ams_unit_id: number;
  ams_id: number;
  tray_id: number;
  global_tray_id: number;
  slot_label: string;
  is_present: boolean;
  is_rfid: boolean;
  tray_uuid: string;
  tray_type: string;
  tray_sub_brands: string;
  tray_color: string;
  remain_percent: number | null;
  nozzle_temp_min: number | null;
  nozzle_temp_max: number | null;
  spoolman_spool_id: number | null;
  spoolman_spool_name: string;
  spoolman_remaining_g: number | null;
  spoolman_initial_g: number | null;
  mapping_status: "linked" | "unmapped" | "swap_detected" | "unverified";
  swap_reason: string;
  previous_spoolman_spool_id: number | null;
  previous_spool_summary: string;
  updated_at: string;
}

export interface AmsUnit {
  id: number;
  printer_id: number;
  ams_id: number;
  unit_type: string;
  label: string;
  slot_count: number;
  humidity: number | null;
  temperature: number | null;
  drying_active: boolean;
  drying_temp: number | null;
  slots: AmsSlot[];
}

export interface Printer {
  id: number;
  name: string;
  model: string;
  connection_mode: "lan" | "cloud";
  ip_address: string;
  serial_number: string;
  enabled: boolean;
  is_simulated: boolean;
  connected: boolean;
  gcode_state: string;
  nozzle_temp: number;
  bed_temp: number;
  chamber_temp: number;
  active_tray_id: number | null;
  last_seen: string | null;
  ams_units: AmsUnit[];
}

export interface SpoolRecommendation {
  spool_id: number;
  display_name: string;
  vendor: string;
  material: string;
  color_hex: string;
  remaining_weight: number;
  initial_weight: number;
  density: number;
  diameter: number;
  score: number;
  match_label: string;
  rfid_tag: string;
}

export interface SpoolmanSpool {
  id: number;
  display_name: string;
  vendor: string;
  material: string;
  color_hex: string;
  initial_weight: number;
  remaining_weight: number;
  used_weight: number;
  density: number;
  diameter: number;
  location: string;
  archived: boolean;
  rfid_tag: string;
}

export interface DeductionAdjustment {
  id: number;
  old_spool_id: number | null;
  new_spool_id: number | null;
  old_grams: number;
  new_grams: number;
  recalculated_by_density: boolean;
  updated_live_slot: boolean;
  note: string;
  created_at: string;
}

export interface FilamentDeduction {
  id: number;
  print_job_id: number;
  slot_label: string;
  global_tray_id: number;
  virtual_filament_id: number;
  spoolman_spool_id: number | null;
  spool_name_snapshot: string;
  color_hex_snapshot: string;
  material_snapshot: string;
  density_snapshot: number;
  diameter_snapshot: number;
  planned_grams: number;
  planned_mm: number;
  deducted_grams: number;
  deducted_mm: number;
  status: "pending_confirmation" | "synced" | "adjusted" | "failed" | "skipped";
  is_auto_refill_part: boolean;
  error_message: string;
  adjustments: DeductionAdjustment[];
}

export interface PrintJob {
  id: number;
  printer_id: number;
  printer_name: string;
  task_id: string;
  filename: string;
  status: "printing" | "completed" | "canceled" | "failed";
  progress_percent: number;
  layer_num: number;
  total_layer_num: number;
  remaining_minutes: number;
  metadata_source: string;
  tracking_mode?: "gcode_layer" | "active_tray" | "percent_estimate" | string;
  auto_refill_occurred: boolean;
  thumbnail_base64: string;
  started_at: string;
  finished_at: string | null;
  deductions: FilamentDeduction[];
}

export interface HistoryKpis {
  total_grams_30d: number;
  prints_tracked_30d: number;
  completed_count: number;
  canceled_count: number;
  synced_percent: number;
  pending_confirmations: number;
  auto_refill_events: number;
}

export interface AppSettings {
  spoolman_url: string;
  swap_policy: "hold" | "auto_match";
  spoolman_connected: boolean;
  spoolman_version: string;
}

export interface WeightPreview {
  original_grams: number;
  deducted_mm: number;
  old_density: number;
  new_density: number;
  new_diameter: number;
  recalculated_grams: number;
  density_changed: boolean;
}

export interface BambuCloudStatus {
  connected: boolean;
  email: string;
  uid: string;
  region: "global" | "cn";
  mqtt_host: string;
}

export interface BambuCloudLoginResponse {
  status:
    | "success"
    | "needs_verification_code"
    | "needs_tfa"
    | "bad_credentials"
    | "network_error"
    | "unknown_error";
  detail: string;
  tfa_key?: string | null;
  account?: BambuCloudStatus | null;
}

export interface BambuCloudDevice {
  serial_number: string;
  name: string;
  model: string;
  online: boolean;
  print_status: string;
  already_added: boolean;
  existing_printer_id: number | null;
}
