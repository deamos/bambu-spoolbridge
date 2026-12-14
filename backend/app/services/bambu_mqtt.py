import asyncio
from collections import deque
import json
import logging
import ssl
import threading
import time
from typing import Any, Optional

import paho.mqtt.client as mqtt

from ..config import settings
from ..database import db_session
from ..models import AppSetting, PrintJob, Printer, utcnow
from .bambu_cloud import BambuCloudClient, extract_uid_from_jwt, get_cloud_credentials, get_cloud_mqtt_host
from .print_tracker import (
    ActivePrintRuntime,
    finalize_print_job,
    record_print_progress,
    start_or_attach_print_job,
)
from .spoolman import SpoolmanClient
from .swap_engine import resolve_active_tray_id, sync_printer_ams_telemetry
from .threemf_parser import ThreeMFMetadata, fetch_3mf_from_printer
from .ws_manager import ws_manager

logger = logging.getLogger(__name__)


def _get_setting(db, key: str, default: str = "") -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row and row.value else default


class PrinterMqttWorker:
    """Manages a single Bambu Lab printer's LAN (:8883) or Bambu Cloud MQTT connection."""

    def __init__(self, printer_id: int, manager: "BambuMqttManager") -> None:
        self.printer_id = printer_id
        self.manager = manager
        self._client: Optional[mqtt.Client] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_gcode_state: str = "IDLE"
        self._active_runtime: Optional[ActivePrintRuntime] = None
        self._last_ams_sync_ts: float = 0.0
        self._last_ws_broadcast_ts: float = 0.0
        self._cached_spools: list[dict[str, Any]] = []
        self._queue_lock = threading.Lock()
        self._pending_payloads: deque[dict[str, Any]] = deque(maxlen=20)
        self._draining: bool = False
        self._logged_ams_schema: bool = False
        self._logged_device_schema: bool = False

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name=f"mqtt-printer-{self.printer_id}")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._client:
            try:
                self._client.disconnect()
            except Exception:
                pass

    def _run_loop(self) -> None:
        with db_session() as db:
            printer = db.query(Printer).filter(Printer.id == self.printer_id).first()
            if not printer or not printer.enabled or printer.is_simulated:
                return
            connection_mode = (printer.connection_mode or "lan").lower()
            ip_address = printer.ip_address
            serial = printer.serial_number
            access_code = settings.decrypt_secret(printer.access_code_enc) if printer.access_code_enc else ""
            cloud_creds = get_cloud_credentials(db) if connection_mode == "cloud" else {}

        if connection_mode == "cloud":
            access_token = cloud_creds.get("access_token", "")
            uid = cloud_creds.get("uid", "") or extract_uid_from_jwt(access_token)
            region = cloud_creds.get("region", "global")
            if not access_token or not uid:
                logger.warning(
                    "Bambu Cloud credentials incomplete for cloud printer %s (%s): token=%s uid=%s",
                    serial,
                    self.printer_id,
                    bool(access_token),
                    bool(uid),
                )
                self._set_connected(False)
                return
            broker_host = get_cloud_mqtt_host(region)
            mqtt_username = f"u_{uid}"
            mqtt_password = access_token
            ssl_ctx = ssl.create_default_context()
            client_id = f"spoolbridge-cloud-{serial}-{int(time.time()) % 10000}"
        else:
            if not ip_address or not access_code:
                logger.warning("LAN IP or access code missing for LAN printer %s", serial)
                self._set_connected(False)
                return
            broker_host = ip_address
            mqtt_username = "bblp"
            mqtt_password = access_code
            ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE
            client_id = f"spoolbridge-{serial}"

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        client.username_pw_set(mqtt_username, mqtt_password)
        client.tls_set_context(ssl_ctx)

        def on_connect(c, _userdata, _flags, reason_code, _props=None):
            if reason_code == 0:
                logger.info(
                    "Connected to Bambu %s MQTT for printer %s (%s)",
                    connection_mode.upper(),
                    serial,
                    broker_host,
                )
                c.subscribe(f"device/{serial}/report")
                # Request full state snapshot immediately
                c.publish(
                    f"device/{serial}/request",
                    json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}),
                )
                self._set_connected(True)
            else:
                logger.warning("MQTT connect failed for %s (%s): %s", serial, broker_host, reason_code)
                self._set_connected(False)

        def on_disconnect(_c, _userdata, _flags, _reason_code, _props=None):
            self._set_connected(False)

        def on_message(_c, _userdata, msg):
            try:
                payload = json.loads(msg.payload.decode("utf-8"))
                if "print" in payload and isinstance(payload["print"], dict):
                    self._enqueue_print_payload(payload["print"])
            except Exception as exc:
                logger.debug("Ignoring malformed MQTT payload for %s: %s", serial, exc)

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        self._client = client

        while not self._stop_event.is_set():
            try:
                client.connect(broker_host, 8883, keepalive=30)
                client.loop_forever()
            except Exception as exc:
                logger.warning("MQTT loop error for printer %s (%s): %s", serial, broker_host, exc)
                self._set_connected(False)
            if not self._stop_event.is_set():
                time.sleep(5)

    def _set_connected(self, connected: bool) -> None:
        with db_session() as db:
            printer = db.query(Printer).filter(Printer.id == self.printer_id).first()
            if printer:
                printer.connected = connected
                printer.last_seen = utcnow()
        self.manager.schedule_coro(ws_manager.broadcast("printer_status", {"printer_id": self.printer_id, "connected": connected}))

    def _enqueue_print_payload(self, print_data: dict[str, Any]) -> None:
        should_schedule = False
        with self._queue_lock:
            self._pending_payloads.append(print_data)
            if not self._draining:
                self._draining = True
                should_schedule = True
        if should_schedule:
            self.manager.schedule_coro(self._drain_payloads())

    async def _drain_payloads(self) -> None:
        while True:
            with self._queue_lock:
                if not self._pending_payloads or self._stop_event.is_set():
                    self._draining = False
                    return
                print_data = self._pending_payloads.popleft()
            try:
                await self._handle_print_payload(print_data)
            except Exception as exc:
                logger.warning("Error handling MQTT payload for printer %s: %s", self.printer_id, exc)

    def _read_printer_context(self) -> Optional[dict[str, Any]]:
        with db_session() as db:
            printer = db.query(Printer).filter(Printer.id == self.printer_id).first()
            if not printer:
                return None

            spoolman_url = _get_setting(db, "spoolman_url", settings.default_spoolman_url)
            swap_policy = _get_setting(db, "swap_policy", settings.default_swap_policy)
            cloud_creds = get_cloud_credentials(db)
            access_code = settings.decrypt_secret(printer.access_code_enc) if printer.access_code_enc else ""

            active_job = (
                db.query(PrintJob)
                .filter(PrintJob.printer_id == printer.id, PrintJob.status == "printing")
                .order_by(PrintJob.started_at.desc())
                .first()
            )
            active_job_info = (
                {
                    "id": active_job.id,
                    "task_id": active_job.task_id or "",
                    "filename": active_job.filename or "",
                    "progress_percent": active_job.progress_percent,
                }
                if active_job
                else None
            )

            return {
                "printer_id": printer.id,
                "serial_number": printer.serial_number,
                "connection_mode": (printer.connection_mode or "lan").lower(),
                "ip_address": printer.ip_address or "",
                "access_code": access_code,
                "gcode_state": printer.gcode_state or "IDLE",
                "spoolman_url": spoolman_url,
                "swap_policy": swap_policy,
                "cloud_creds": cloud_creds,
                "active_job": active_job_info,
            }

    async def _fetch_job_metadata(
        self,
        ctx: dict[str, Any],
        print_data: dict[str, Any],
        filename: str,
        task_id: str,
    ) -> tuple[Optional[ThreeMFMetadata], Optional[str]]:
        meta: Optional[ThreeMFMetadata] = None
        meta_source: Optional[str] = None
        cloud_creds = ctx["cloud_creds"]
        ip_address = ctx["ip_address"]
        access_code = ctx["access_code"]
        serial_number = ctx["serial_number"]

        if ctx["connection_mode"] == "cloud":
            if cloud_creds.get("access_token"):
                cloud_client = BambuCloudClient(region=cloud_creds.get("region", "global"))
                meta = await cloud_client.get_task_metadata(
                    access_token=cloud_creds["access_token"],
                    task_id=task_id,
                    serial_number=serial_number,
                    filename=filename,
                )
                if meta and meta.filaments:
                    meta_source = "Bambu Cloud + MQTT"
                    # Opportunistically enrich with per-layer G-code curves via local FTPS if LAN credentials exist
                    if not meta.per_layer_fractions and ip_address and access_code:
                        ftps_meta = await asyncio.to_thread(
                            fetch_3mf_from_printer,
                            ip_address,
                            access_code,
                            str(print_data.get("gcode_file") or filename),
                        )
                        if ftps_meta and ftps_meta.per_layer_fractions:
                            meta.per_layer_fractions = ftps_meta.per_layer_fractions
                            meta_source = "Bambu Cloud + 3MF"
            if (not meta or not meta.filaments) and ip_address and access_code:
                meta = await asyncio.to_thread(
                    fetch_3mf_from_printer,
                    ip_address,
                    access_code,
                    str(print_data.get("gcode_file") or filename),
                )
                if meta and meta.filaments:
                    meta_source = "3MF + MQTT"
        else:
            # Fetch .3mf metadata off the event loop via local FTPS
            if ip_address and access_code:
                meta = await asyncio.to_thread(
                    fetch_3mf_from_printer,
                    ip_address,
                    access_code,
                    str(print_data.get("gcode_file") or filename),
                )
                if meta and meta.filaments:
                    meta_source = "3MF + MQTT"
            # Optional Bambu Cloud fallback if FTPS failed and user is signed in
            if (not meta or not meta.filaments) and cloud_creds.get("access_token"):
                cloud_client = BambuCloudClient(region=cloud_creds.get("region", "global"))
                meta = await cloud_client.get_task_metadata(
                    access_token=cloud_creds["access_token"],
                    task_id=task_id,
                    serial_number=serial_number,
                    filename=filename,
                )
                if meta and meta.filaments:
                    meta_source = "Bambu Cloud + MQTT"

        return meta, meta_source

    def _persist_telemetry_and_progress(
        self,
        print_data: dict[str, Any],
        gcode_state: str,
        cached_spools: list[dict[str, Any]],
        new_job_meta: Optional[ThreeMFMetadata],
        new_job_meta_source: Optional[str],
        should_start_new_job: bool,
    ) -> dict[str, Any]:
        with db_session() as db:
            printer = db.query(Printer).filter(Printer.id == self.printer_id).first()
            if not printer:
                return {"swap_slots": [], "finish_job_id": None, "finish_status": None}

            # Update printer live telemetry
            printer.connected = True
            printer.last_seen = utcnow()
            if "nozzle_temper" in print_data:
                printer.nozzle_temp = float(print_data["nozzle_temper"] or 0.0)
            if "bed_temper" in print_data:
                printer.bed_temp = float(print_data["bed_temper"] or 0.0)
            if "chamber_temper" in print_data:
                printer.chamber_temp = float(print_data["chamber_temper"] or 0.0)

            device_data = print_data.get("device")
            if isinstance(device_data, dict):
                if "nozzle_temper" not in print_data:
                    ext_info = (device_data.get("extruder") or {}).get("info")
                    if isinstance(ext_info, list) and ext_info and isinstance(ext_info[0], dict):
                        raw_t = ext_info[0].get("temp")
                        if raw_t is not None:
                            try:
                                printer.nozzle_temp = float(int(raw_t) & 0xFFFF)
                            except (TypeError, ValueError):
                                pass
                if "chamber_temper" not in print_data:
                    ctc_temp = ((device_data.get("ctc") or {}).get("info") or {}).get("temp")
                    if ctc_temp is not None:
                        try:
                            printer.chamber_temp = float(int(ctc_temp) & 0xFFFF)
                        except (TypeError, ValueError):
                            pass

            # One-time compact telemetry schema log per printer to aid debugging new models (e.g., H3C/H2D/H2C)
            if not self._logged_ams_schema and isinstance(print_data.get("ams"), dict):
                ams_raw = print_data["ams"]
                unit_summaries = [
                    {k: v for k, v in u.items() if k != "tray"}
                    for u in (ams_raw.get("ams") or [])
                    if isinstance(u, dict)
                ]
                logger.info(
                    "AMS telemetry schema for %s (%s): tray_now=%r units=%s",
                    printer.serial_number,
                    printer.model,
                    ams_raw.get("tray_now"),
                    unit_summaries,
                )
                self._logged_ams_schema = True
            if not self._logged_device_schema and isinstance(device_data, dict):
                logger.info(
                    "Device telemetry schema for %s (%s): keys=%s extruder=%r ams=%r",
                    printer.serial_number,
                    printer.model,
                    sorted(device_data.keys()),
                    device_data.get("extruder"),
                    device_data.get("ams"),
                )
                self._logged_device_schema = True

            # 1. Dynamic multi-AMS & External Spool telemetry + 4-Layer Swap Detection
            swap_events = []
            if "ams" in print_data or "vt_tray" in print_data:
                swap_events = sync_printer_ams_telemetry(db, printer, print_data, cached_spools)
            swap_slots = [ev.slot_label for ev in swap_events]

            # Resolve active/extruding tray AFTER AMS slots are synced so (ams_id, slot_id) matches DB slots
            resolved_tray = resolve_active_tray_id(db, printer.id, print_data)
            if resolved_tray is not None:
                printer.active_tray_id = resolved_tray

            # 2. Print Job Lifecycle & Auto-Refill Tracking
            printer.gcode_state = gcode_state
            finish_job_id: Optional[int] = None
            finish_status: Optional[str] = None

            if gcode_state in ("RUNNING", "PREPARE"):
                active_job = (
                    db.query(PrintJob)
                    .filter(PrintJob.printer_id == printer.id, PrintJob.status == "printing")
                    .order_by(PrintJob.started_at.desc())
                    .first()
                )
                if not active_job and should_start_new_job:
                    filename = str(print_data.get("subtask_name") or print_data.get("gcode_file") or "Print.3mf")
                    task_id = str(print_data.get("task_id") or "").strip()
                    ams_mapping = print_data.get("ams_mapping") or []
                    if not isinstance(ams_mapping, list):
                        ams_mapping = []
                    ams_mapping2 = print_data.get("ams_mapping2") or []
                    if not isinstance(ams_mapping2, list):
                        ams_mapping2 = []
                    active_job, self._active_runtime = start_or_attach_print_job(
                        db=db,
                        printer=printer,
                        filename=(new_job_meta.filename if new_job_meta and new_job_meta.filename else filename),
                        task_id=task_id,
                        ams_mapping=[int(x) for x in ams_mapping if isinstance(x, (int, str)) and str(x).lstrip("-").isdigit()],
                        ams_mapping2=ams_mapping2,
                        metadata=new_job_meta,
                        total_layers=int(print_data.get("total_layer_num") or 0),
                        metadata_source=new_job_meta_source,
                    )

                if active_job:
                    if not self._active_runtime or self._active_runtime.job_id != active_job.id:
                        self._active_runtime = ActivePrintRuntime(job_id=active_job.id)
                    record_print_progress(
                        db=db,
                        job=active_job,
                        runtime=self._active_runtime,
                        progress_percent=int(print_data.get("mc_percent") or active_job.progress_percent),
                        layer_num=int(print_data.get("layer_num") or active_job.layer_num),
                        total_layer_num=int(print_data.get("total_layer_num") or active_job.total_layer_num),
                        remaining_minutes=int(print_data.get("mc_remaining_time") or active_job.remaining_minutes),
                        active_tray_id=printer.active_tray_id,
                    )

            elif gcode_state in ("FINISH", "FAILED", "IDLE"):
                active_job = (
                    db.query(PrintJob)
                    .filter(PrintJob.printer_id == printer.id, PrintJob.status == "printing")
                    .order_by(PrintJob.started_at.desc())
                    .first()
                )
                if active_job:
                    if print_data.get("mc_percent") is not None:
                        try:
                            active_job.progress_percent = max(
                                active_job.progress_percent, int(print_data["mc_percent"])
                            )
                        except (TypeError, ValueError):
                            pass
                    finish_job_id = active_job.id
                    finish_status = (
                        "completed"
                        if (gcode_state == "FINISH" or (gcode_state == "IDLE" and active_job.progress_percent >= 99))
                        else "canceled"
                    )

            return {
                "swap_slots": swap_slots,
                "finish_job_id": finish_job_id,
                "finish_status": finish_status,
            }

    async def _finalize_job_by_id(
        self,
        job_id: int,
        final_status: str,
        spoolman_client: SpoolmanClient,
        swap_policy: str,
    ) -> None:
        if spoolman_client.configured:
            try:
                self._cached_spools = await spoolman_client.list_spools()
                self._last_ams_sync_ts = time.monotonic()
            except Exception:
                pass

        with db_session() as db:
            job = db.query(PrintJob).filter(PrintJob.id == job_id).first()
            if not job or job.status != "printing":
                return
            await finalize_print_job(
                db=db,
                job=job,
                runtime=self._active_runtime,
                final_status=final_status,
                spoolman_client=spoolman_client,
                spoolman_spools=self._cached_spools,
                swap_policy=swap_policy,
            )
        self._active_runtime = None

    async def _handle_print_payload(self, print_data: dict[str, Any]) -> None:
        # Phase 1: Short DB read off the event loop (no DB connection held across awaits)
        ctx = await asyncio.to_thread(self._read_printer_context)
        if not ctx:
            return

        spoolman_client = SpoolmanClient(ctx["spoolman_url"])
        swap_policy = ctx["swap_policy"]

        # Phase 2: Refresh Spoolman spool cache at most once every 15s (even on errors)
        now = time.monotonic()
        if spoolman_client.configured and (now - self._last_ams_sync_ts > 15.0 or (self._last_ams_sync_ts == 0.0 and not self._cached_spools)):
            self._last_ams_sync_ts = now
            try:
                self._cached_spools = await spoolman_client.list_spools()
            except Exception as exc:
                logger.debug("Spoolman cache refresh failed: %s", exc)

        gcode_state = str(print_data.get("gcode_state") or ctx["gcode_state"] or "IDLE").upper()
        prev_state = self._last_gcode_state
        self._last_gcode_state = gcode_state
        state_changed = gcode_state != prev_state

        active_job_info = ctx["active_job"]
        should_start_new_job = False
        new_job_meta: Optional[ThreeMFMetadata] = None
        new_job_meta_source: Optional[str] = None
        job_finalized = False

        if gcode_state in ("RUNNING", "PREPARE"):
            incoming_task_id = str(print_data.get("task_id") or "").strip()
            incoming_subtask = str(print_data.get("subtask_name") or "").strip()

            # If a different print started (e.g. while container was restarting), finalize the stale job first
            if active_job_info:
                task_changed = (
                    bool(incoming_task_id)
                    and incoming_task_id != "0"
                    and bool(active_job_info["task_id"])
                    and active_job_info["task_id"] != "0"
                    and incoming_task_id != active_job_info["task_id"]
                )
                name_changed = (
                    not task_changed
                    and bool(incoming_subtask)
                    and bool(active_job_info["filename"])
                    and incoming_subtask.lower().replace(".gcode.3mf", "").replace(".3mf", "")
                    != active_job_info["filename"].lower().replace(".gcode.3mf", "").replace(".3mf", "")
                    and (not active_job_info["task_id"] or active_job_info["task_id"] == "0")
                )
                if task_changed or name_changed:
                    logger.info(
                        "Detected new print (%s / %s) superseding stale active job #%s (%s / %s); finalizing old job",
                        incoming_task_id,
                        incoming_subtask,
                        active_job_info["id"],
                        active_job_info["task_id"],
                        active_job_info["filename"],
                    )
                    stale_status = "completed" if active_job_info["progress_percent"] >= 99 else "canceled"
                    await self._finalize_job_by_id(
                        job_id=active_job_info["id"],
                        final_status=stale_status,
                        spoolman_client=spoolman_client,
                        swap_policy=swap_policy,
                    )
                    active_job_info = None
                    job_finalized = True

            if not active_job_info:
                should_start_new_job = True
                filename = str(print_data.get("subtask_name") or print_data.get("gcode_file") or "Print.3mf")
                ams_mapping = print_data.get("ams_mapping") or []
                ams_mapping2 = print_data.get("ams_mapping2") or []
                logger.info(
                    "Starting print job '%s' (task_id=%s) on %s: ams_mapping=%s ams_mapping2=%s",
                    filename,
                    incoming_task_id,
                    ctx["serial_number"],
                    ams_mapping if isinstance(ams_mapping, list) else [],
                    ams_mapping2 if isinstance(ams_mapping2, list) else [],
                )
                new_job_meta, new_job_meta_source = await self._fetch_job_metadata(
                    ctx=ctx,
                    print_data=print_data,
                    filename=filename,
                    task_id=incoming_task_id,
                )

        # Phase 3: Short DB write off the event loop (commits and closes session immediately)
        result = await asyncio.to_thread(
            self._persist_telemetry_and_progress,
            print_data,
            gcode_state,
            self._cached_spools,
            new_job_meta,
            new_job_meta_source,
            should_start_new_job,
        )

        # Phase 4: Finalize finished/canceled print job if needed
        if result["finish_job_id"] is not None and result["finish_status"]:
            await self._finalize_job_by_id(
                job_id=result["finish_job_id"],
                final_status=result["finish_status"],
                spoolman_client=spoolman_client,
                swap_policy=swap_policy,
            )
            job_finalized = True

        # Phase 5: Broadcast over WebSocket with zero DB sessions held (throttled for steady telemetry)
        swap_slots = result["swap_slots"]
        if swap_slots:
            await ws_manager.broadcast(
                "swap_detected",
                {"printer_id": self.printer_id, "slots": swap_slots},
            )
        if job_finalized:
            await ws_manager.broadcast("history_updated", {"printer_id": self.printer_id})

        now_ws = time.monotonic()
        if state_changed or swap_slots or job_finalized or should_start_new_job or (now_ws - self._last_ws_broadcast_ts >= 1.0):
            self._last_ws_broadcast_ts = now_ws
            await ws_manager.broadcast("telemetry_update", {"printer_id": self.printer_id})


class BambuMqttManager:
    """Coordinates MQTT workers for all configured Bambu Lab printers."""

    def __init__(self) -> None:
        self._workers: dict[int, PrinterMqttWorker] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def schedule_coro(self, coro) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    def start_all(self) -> None:
        with db_session() as db:
            printers = db.query(Printer).filter(Printer.enabled.is_(True), Printer.is_simulated.is_(False)).all()
            ids = [p.id for p in printers]
        for pid in ids:
            self.start_printer(pid)

    def start_printer(self, printer_id: int) -> None:
        self.stop_printer(printer_id)
        worker = PrinterMqttWorker(printer_id, self)
        self._workers[printer_id] = worker
        worker.start()

    def stop_printer(self, printer_id: int) -> None:
        worker = self._workers.pop(printer_id, None)
        if worker:
            worker.stop()

    def stop_all(self) -> None:
        for pid in list(self._workers.keys()):
            self.stop_printer(pid)

    def restart_cloud_printers(self) -> None:
        """Restart all enabled cloud-mode printers after Bambu Cloud login or logout."""
        with db_session() as db:
            printers = (
                db.query(Printer)
                .filter(
                    Printer.enabled.is_(True),
                    Printer.is_simulated.is_(False),
                    Printer.connection_mode == "cloud",
                )
                .all()
            )
            ids = [p.id for p in printers]
        for pid in ids:
            self.start_printer(pid)


mqtt_manager = BambuMqttManager()
