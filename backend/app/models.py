from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Printer(Base):
    __tablename__ = "printers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    model: Mapped[str] = mapped_column(String(80), default="Bambu Lab Printer")
    connection_mode: Mapped[str] = mapped_column(String(16), default="lan")  # lan | cloud
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    serial_number: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    access_code_enc: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)

    # Live status telemetry
    connected: Mapped[bool] = mapped_column(Boolean, default=False)
    gcode_state: Mapped[str] = mapped_column(String(40), default="IDLE")
    nozzle_temp: Mapped[float] = mapped_column(Float, default=0.0)
    bed_temp: Mapped[float] = mapped_column(Float, default=0.0)
    chamber_temp: Mapped[float] = mapped_column(Float, default=0.0)
    active_tray_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_seen: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    ams_units: Mapped[list["AmsUnit"]] = relationship(
        "AmsUnit", back_populates="printer", cascade="all, delete-orphan", order_by="AmsUnit.ams_id"
    )
    print_jobs: Mapped[list["PrintJob"]] = relationship(
        "PrintJob", back_populates="printer", cascade="all, delete-orphan"
    )


class AmsUnit(Base):
    """Represents any dynamically discovered filament unit (AMS, AMS Lite, AMS 2 Pro, AMS HT, External)."""

    __tablename__ = "ams_units"
    __table_args__ = (UniqueConstraint("printer_id", "ams_id", name="uq_printer_ams_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), nullable=False)
    ams_id: Mapped[int] = mapped_column(Integer, nullable=False)  # 0..3 standard, 128+ HT, 254/255 external
    unit_type: Mapped[str] = mapped_column(String(40), default="AMS")  # AMS, AMS Lite, AMS 2 Pro, AMS HT, External
    label: Mapped[str] = mapped_column(String(80), default="AMS Unit A")
    slot_count: Mapped[int] = mapped_column(Integer, default=4)
    humidity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    temperature: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    drying_active: Mapped[bool] = mapped_column(Boolean, default=False)
    drying_temp: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    printer: Mapped["Printer"] = relationship("Printer", back_populates="ams_units")
    slots: Mapped[list["AmsSlot"]] = relationship(
        "AmsSlot", back_populates="ams_unit", cascade="all, delete-orphan", order_by="AmsSlot.tray_id"
    )


class AmsSlot(Base):
    """Represents any physical or virtual filament slot (scales dynamically from 1 to 24+ per printer)."""

    __tablename__ = "ams_slots"
    __table_args__ = (UniqueConstraint("printer_id", "ams_id", "tray_id", name="uq_printer_ams_tray"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), nullable=False)
    ams_unit_id: Mapped[int] = mapped_column(ForeignKey("ams_units.id", ondelete="CASCADE"), nullable=False)
    ams_id: Mapped[int] = mapped_column(Integer, nullable=False)
    tray_id: Mapped[int] = mapped_column(Integer, nullable=False)
    global_tray_id: Mapped[int] = mapped_column(Integer, nullable=False)
    slot_label: Mapped[str] = mapped_column(String(24), nullable=False)  # e.g., A1..A4, B1..B4, C1, EXT

    # Live printer telemetry
    is_present: Mapped[bool] = mapped_column(Boolean, default=False)
    is_rfid: Mapped[bool] = mapped_column(Boolean, default=False)
    tray_uuid: Mapped[str] = mapped_column(String(64), default="")
    tray_type: Mapped[str] = mapped_column(String(64), default="")
    tray_sub_brands: Mapped[str] = mapped_column(String(120), default="")
    tray_color: Mapped[str] = mapped_column(String(16), default="#64748B")  # normalized #RRGGBB
    remain_percent: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    nozzle_temp_min: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    nozzle_temp_max: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Spoolman mapping & swap guard state
    spoolman_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    spoolman_spool_name: Mapped[str] = mapped_column(String(200), default="")
    spoolman_remaining_g: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    spoolman_initial_g: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    mapping_status: Mapped[str] = mapped_column(
        String(32), default="unmapped"
    )  # linked | unmapped | swap_detected | unverified
    swap_reason: Mapped[str] = mapped_column(String(200), default="")

    # Snapshot of previous spool for Before -> After UI
    previous_spoolman_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    previous_spool_summary: Mapped[str] = mapped_column(String(240), default="")

    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    ams_unit: Mapped["AmsUnit"] = relationship("AmsUnit", back_populates="slots")


class SwapEvent(Base):
    __tablename__ = "swap_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), nullable=False)
    slot_id: Mapped[int] = mapped_column(ForeignKey("ams_slots.id", ondelete="CASCADE"), nullable=False)
    slot_label: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    previous_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    previous_spool_summary: Mapped[str] = mapped_column(String(240), default="")
    detected_tray_uuid: Mapped[str] = mapped_column(String(64), default="")
    detected_material: Mapped[str] = mapped_column(String(64), default="")
    detected_color: Mapped[str] = mapped_column(String(16), default="#64748B")
    status: Mapped[str] = mapped_column(String(32), default="open")  # open | resolved | dismissed
    resolved_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PrintJob(Base):
    __tablename__ = "print_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    printer_id: Mapped[int] = mapped_column(ForeignKey("printers.id", ondelete="CASCADE"), nullable=False)
    task_id: Mapped[str] = mapped_column(String(120), default="")
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="printing"
    )  # printing | completed | canceled | failed
    progress_percent: Mapped[int] = mapped_column(Integer, default=0)
    layer_num: Mapped[int] = mapped_column(Integer, default=0)
    total_layer_num: Mapped[int] = mapped_column(Integer, default=0)
    remaining_minutes: Mapped[int] = mapped_column(Integer, default=0)
    metadata_source: Mapped[str] = mapped_column(String(40), default="3MF + MQTT")
    tracking_mode: Mapped[str] = mapped_column(
        String(32), default="percent_estimate"
    )  # gcode_layer | active_tray | percent_estimate
    auto_refill_occurred: Mapped[bool] = mapped_column(Boolean, default=False)
    thumbnail_base64: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    printer: Mapped["Printer"] = relationship("Printer", back_populates="print_jobs")
    deductions: Mapped[list["FilamentDeduction"]] = relationship(
        "FilamentDeduction", back_populates="print_job", cascade="all, delete-orphan"
    )


class FilamentDeduction(Base):
    __tablename__ = "filament_deductions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    print_job_id: Mapped[int] = mapped_column(ForeignKey("print_jobs.id", ondelete="CASCADE"), nullable=False)
    slot_label: Mapped[str] = mapped_column(String(24), default="")
    global_tray_id: Mapped[int] = mapped_column(Integer, default=0)
    virtual_filament_id: Mapped[int] = mapped_column(Integer, default=0)

    spoolman_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    spool_name_snapshot: Mapped[str] = mapped_column(String(200), default="Unmapped Spool")
    color_hex_snapshot: Mapped[str] = mapped_column(String(16), default="#64748B")
    material_snapshot: Mapped[str] = mapped_column(String(64), default="PLA")
    density_snapshot: Mapped[float] = mapped_column(Float, default=1.24)
    diameter_snapshot: Mapped[float] = mapped_column(Float, default=1.75)

    planned_grams: Mapped[float] = mapped_column(Float, default=0.0)
    planned_mm: Mapped[float] = mapped_column(Float, default=0.0)
    deducted_grams: Mapped[float] = mapped_column(Float, default=0.0)
    deducted_mm: Mapped[float] = mapped_column(Float, default=0.0)

    status: Mapped[str] = mapped_column(
        String(32), default="pending_confirmation"
    )  # pending_confirmation | synced | adjusted | failed | skipped
    is_auto_refill_part: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    print_job: Mapped["PrintJob"] = relationship("PrintJob", back_populates="deductions")
    adjustments: Mapped[list["DeductionAdjustment"]] = relationship(
        "DeductionAdjustment", back_populates="deduction", cascade="all, delete-orphan"
    )


class DeductionAdjustment(Base):
    """Immutable audit trail for retroactive history spool reassignments and weight corrections."""

    __tablename__ = "deduction_adjustments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deduction_id: Mapped[int] = mapped_column(ForeignKey("filament_deductions.id", ondelete="CASCADE"), nullable=False)
    old_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    new_spool_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    old_grams: Mapped[float] = mapped_column(Float, default=0.0)
    new_grams: Mapped[float] = mapped_column(Float, default=0.0)
    recalculated_by_density: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_live_slot: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    deduction: Mapped["FilamentDeduction"] = relationship("FilamentDeduction", back_populates="adjustments")
