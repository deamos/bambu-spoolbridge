from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PrinterCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    model: str = Field(default="Bambu Lab X1-Carbon", max_length=80)
    connection_mode: str = Field(default="lan", pattern="^(lan|cloud)$")
    ip_address: str = Field(default="", max_length=64)
    serial_number: str = Field(..., min_length=4, max_length=64)
    access_code: str = Field(default="", max_length=64)
    enabled: bool = True
    is_simulated: bool = False

    @model_validator(mode="after")
    def validate_mode_fields(self) -> "PrinterCreate":
        if self.connection_mode == "lan" and not self.is_simulated:
            if len(self.ip_address.strip()) < 3:
                raise ValueError("LAN IP address is required for LAN mode printers")
            if len(self.access_code.strip()) < 4:
                raise ValueError("LAN access code is required for LAN mode printers")
        return self


class PrinterUpdate(BaseModel):
    name: Optional[str] = None
    model: Optional[str] = None
    connection_mode: Optional[str] = Field(default=None, pattern="^(lan|cloud)$")
    ip_address: Optional[str] = None
    access_code: Optional[str] = None
    enabled: Optional[bool] = None


class AmsSlotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    printer_id: int
    ams_unit_id: int
    ams_id: int
    tray_id: int
    global_tray_id: int
    slot_label: str
    is_present: bool
    is_rfid: bool
    tray_uuid: str
    tray_type: str
    tray_sub_brands: str
    tray_color: str
    remain_percent: Optional[int] = None
    nozzle_temp_min: Optional[int] = None
    nozzle_temp_max: Optional[int] = None
    spoolman_spool_id: Optional[int] = None
    spoolman_spool_name: str
    spoolman_remaining_g: Optional[float] = None
    spoolman_initial_g: Optional[float] = None
    mapping_status: str
    swap_reason: str
    previous_spoolman_spool_id: Optional[int] = None
    previous_spool_summary: str
    updated_at: datetime


class AmsUnitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    printer_id: int
    ams_id: int
    unit_type: str
    label: str
    slot_count: int
    humidity: Optional[int] = None
    temperature: Optional[float] = None
    drying_active: bool
    drying_temp: Optional[float] = None
    slots: list[AmsSlotOut] = []


class PrinterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    model: str
    connection_mode: str = "lan"
    ip_address: str
    serial_number: str
    enabled: bool
    is_simulated: bool
    connected: bool
    gcode_state: str
    nozzle_temp: float
    bed_temp: float
    chamber_temp: float
    active_tray_id: Optional[int] = None
    last_seen: Optional[datetime] = None
    ams_units: list[AmsUnitOut] = []


class SlotAssignRequest(BaseModel):
    spoolman_spool_id: Optional[int] = None
    save_rfid_tag: bool = True


class SwapEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    printer_id: int
    slot_id: int
    slot_label: str
    reason: str
    previous_spool_id: Optional[int] = None
    previous_spool_summary: str
    detected_tray_uuid: str
    detected_material: str
    detected_color: str
    status: str
    resolved_spool_id: Optional[int] = None
    created_at: datetime
    resolved_at: Optional[datetime] = None


class SpoolRecommendation(BaseModel):
    spool_id: int
    display_name: str
    vendor: str
    material: str
    color_hex: str
    remaining_weight: float
    initial_weight: float
    density: float
    diameter: float
    score: float
    match_label: str
    rfid_tag: str = ""


class DeductionAdjustmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    old_spool_id: Optional[int] = None
    new_spool_id: Optional[int] = None
    old_grams: float
    new_grams: float
    recalculated_by_density: bool
    updated_live_slot: bool
    note: str
    created_at: datetime


class FilamentDeductionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    print_job_id: int
    slot_label: str
    global_tray_id: int
    virtual_filament_id: int
    spoolman_spool_id: Optional[int] = None
    spool_name_snapshot: str
    color_hex_snapshot: str
    material_snapshot: str
    density_snapshot: float
    diameter_snapshot: float
    planned_grams: float
    planned_mm: float
    deducted_grams: float
    deducted_mm: float
    status: str
    is_auto_refill_part: bool
    error_message: str
    adjustments: list[DeductionAdjustmentOut] = []


class PrintJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    printer_id: int
    printer_name: str = ""
    task_id: str
    filename: str
    status: str
    progress_percent: int
    layer_num: int
    total_layer_num: int
    remaining_minutes: int
    metadata_source: str
    tracking_mode: str = "percent_estimate"
    auto_refill_occurred: bool
    thumbnail_base64: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    deductions: list[FilamentDeductionOut] = []


class ReassignDeductionRequest(BaseModel):
    new_spoolman_spool_id: int
    overflow_spoolman_spool_id: Optional[int] = None
    override_grams: Optional[float] = Field(default=None, ge=0.0)
    use_density_recalculation: bool = True
    also_update_live_slot: bool = False
    note: str = Field(default="", max_length=255)


class ConfirmPendingDeductionRequest(BaseModel):
    spoolman_spool_id: int
    override_grams: Optional[float] = Field(default=None, ge=0.0)
    also_update_live_slot: bool = True


class HistoryKpisOut(BaseModel):
    total_grams_30d: float
    prints_tracked_30d: int
    completed_count: int
    canceled_count: int
    synced_percent: float
    pending_confirmations: int
    auto_refill_events: int


class SettingsOut(BaseModel):
    spoolman_url: str
    swap_policy: str  # "hold" | "auto_match"
    spoolman_connected: bool = False
    spoolman_version: str = ""


class SettingsUpdate(BaseModel):
    spoolman_url: Optional[str] = None
    swap_policy: Optional[str] = Field(default=None, pattern="^(hold|auto_match)$")


class CreateSpoolRequest(BaseModel):
    filament_id: int
    initial_weight: Optional[float] = None
    remaining_weight: Optional[float] = None
    location: Optional[str] = None
    lot_nr: Optional[str] = None
    comment: Optional[str] = None
    bambu_tray_uuid: Optional[str] = None


class SimulatedTelemetryRequest(BaseModel):
    event: str = Field(..., description="swap_slot | auto_refill | start_print | finish_print | cancel_print")
    payload: dict[str, Any] = Field(default_factory=dict)


class BambuCloudStatusOut(BaseModel):
    connected: bool
    email: str = ""
    uid: str = ""
    region: str = "global"
    mqtt_host: str = "us.mqtt.bambulab.com"


class BambuCloudLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    password: str = Field(..., min_length=1, max_length=200)
    region: str = Field(default="global", pattern="^(global|cn)$")


class BambuCloudVerifyRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=200)
    code: str = Field(..., min_length=4, max_length=32)
    region: str = Field(default="global", pattern="^(global|cn)$")
    tfa_key: Optional[str] = None


class BambuCloudLoginResponse(BaseModel):
    status: str  # success | needs_verification_code | needs_tfa | bad_credentials | network_error | unknown_error
    detail: str = ""
    tfa_key: Optional[str] = None
    account: Optional[BambuCloudStatusOut] = None


class BambuCloudDeviceOut(BaseModel):
    serial_number: str
    name: str
    model: str
    online: bool = False
    print_status: str = "IDLE"
    already_added: bool = False
    existing_printer_id: Optional[int] = None


class BambuCloudImportRequest(BaseModel):
    serial_numbers: list[str] = Field(default_factory=list)


class BambuCloudUidUpdateRequest(BaseModel):
    uid: str = Field(..., min_length=1, max_length=64)
