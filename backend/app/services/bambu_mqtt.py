import asyncio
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
from .swap_engine import sync_printer_ams_telemetry
from .threemf_parser import fetch_3mf_from_printer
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
        self._cached_spools: list[dict[str, Any]] = []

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
                    self.manager.schedule_coro(self._handle_print_payload(payload["print"]))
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

    async def _handle_print_payload(self, print_data: dict[str, Any]) -> None:
        with db_session() as db:
            printer = db.query(Printer).filter(Printer.id == self.printer_id).first()
            if not printer:
                return

            spoolman_url = _get_setting(db, "spoolman_url", settings.default_spoolman_url)
            swap_policy = _get_setting(db, "swap_policy", settings.default_swap_policy)
            spoolman_client = SpoolmanClient(spoolman_url)

            # Refresh Spoolman spool cache every 15s (or immediately on state transitions)
            now = time.monotonic()
            if spoolman_client.configured and (now - self._last_ams_sync_ts > 15.0 or not self._cached_spools):
                try:
                    self._cached_spools = await spoolman_client.list_spools()
                    self._last_ams_sync_ts = now
                except Exception as exc:
                    logger.debug("Spoolman cache refresh failed: %s", exc)

            # Update printer live telemetry
            printer.connected = True
            printer.last_seen = utcnow()
            if "nozzle_temper" in print_data:
                printer.nozzle_temp = float(print_data["nozzle_temper"] or 0.0)
            if "bed_temper" in print_data:
                printer.bed_temp = float(print_data["bed_temper"] or 0.0)
            if "chamber_temper" in print_data:
                printer.chamber_temp = float(print_data["chamber_temper"] or 0.0)

            ams_data = print_data.get("ams") or {}
            tray_now_raw = ams_data.get("tray_now")
            if tray_now_raw is not None:
                try:
                    printer.active_tray_id = int(tray_now_raw)
                except (TypeError, ValueError):
                    pass

            # 1. Dynamic multi-AMS & External Spool telemetry + 4-Layer Swap Detection
            swap_events = []
            if "ams" in print_data or "vt_tray" in print_data:
                swap_events = sync_printer_ams_telemetry(db, printer, print_data, self._cached_spools)

            # 2. Print Job Lifecycle & Auto-Refill Tracking
            gcode_state = str(print_data.get("gcode_state") or printer.gcode_state or "IDLE").upper()
            printer.gcode_state = gcode_state

            prev_state = self._last_gcode_state
            self._last_gcode_state = gcode_state

            if gcode_state in ("RUNNING", "PREPARE"):
                active_job = (
                    db.query(PrintJob)
                    .filter(PrintJob.printer_id == printer.id, PrintJob.status == "printing")
                    .order_by(PrintJob.started_at.desc())
                    .first()
                )
                incoming_task_id = str(print_data.get("task_id") or "").strip()
                incoming_subtask = str(print_data.get("subtask_name") or "").strip()

                # If a different print started (e.g. while container was restarting), finalize the stale job first
                if active_job:
                    task_changed = (
                        bool(incoming_task_id)
                        and incoming_task_id != "0"
                        and bool(active_job.task_id)
                        and active_job.task_id != "0"
                        and incoming_task_id != active_job.task_id
                    )
                    name_changed = (
                        not task_changed
                        and bool(incoming_subtask)
                        and bool(active_job.filename)
                        and incoming_subtask.lower().replace(".gcode.3mf", "").replace(".3mf", "")
                        != active_job.filename.lower().replace(".gcode.3mf", "").replace(".3mf", "")
                        and (not active_job.task_id or active_job.task_id == "0")
                    )
                    if task_changed or name_changed:
                        logger.info(
                            "Detected new print (%s / %s) superseding stale active job #%s (%s / %s); finalizing old job",
                            incoming_task_id,
                            incoming_subtask,
                            active_job.id,
                            active_job.task_id,
                            active_job.filename,
                        )
                        stale_status = "completed" if active_job.progress_percent >= 99 else "canceled"
                        if spoolman_client.configured:
                            try:
                                self._cached_spools = await spoolman_client.list_spools()
                            except Exception:
                                pass
                        await finalize_print_job(
                            db=db,
                            job=active_job,
                            runtime=self._active_runtime,
                            final_status=stale_status,
                            spoolman_client=spoolman_client,
                            spoolman_spools=self._cached_spools,
                            swap_policy=swap_policy,
                        )
                        self._active_runtime = None
                        active_job = None

                if not active_job:
                    filename = str(print_data.get("subtask_name") or print_data.get("gcode_file") or "Print.3mf")
                    task_id = incoming_task_id
                    ams_mapping = print_data.get("ams_mapping") or []
                    if not isinstance(ams_mapping, list):
                        ams_mapping = []
                    ams_mapping2 = print_data.get("ams_mapping2") or []
                    if not isinstance(ams_mapping2, list):
                        ams_mapping2 = []
                    logger.info(
                        "Starting print job '%s' (task_id=%s) on %s: ams_mapping=%s ams_mapping2=%s",
                        filename,
                        task_id,
                        printer.serial_number,
                        ams_mapping,
                        ams_mapping2,
                    )
                    access_code = settings.decrypt_secret(printer.access_code_enc) if printer.access_code_enc else ""
                    cloud_creds = get_cloud_credentials(db)
                    meta = None
                    meta_source: Optional[str] = None

                    if (printer.connection_mode or "lan").lower() == "cloud":
                        if cloud_creds.get("access_token"):
                            cloud_client = BambuCloudClient(region=cloud_creds.get("region", "global"))
                            meta = await cloud_client.get_task_metadata(
                                access_token=cloud_creds["access_token"],
                                task_id=task_id,
                                serial_number=printer.serial_number,
                                filename=filename,
                            )
                            if meta and meta.filaments:
                                meta_source = "Bambu Cloud + MQTT"
                                # Opportunistically enrich with per-layer G-code curves via local FTPS if LAN credentials exist
                                if not meta.per_layer_fractions and printer.ip_address and access_code:
                                    ftps_meta = await asyncio.to_thread(
                                        fetch_3mf_from_printer,
                                        printer.ip_address,
                                        access_code,
                                        str(print_data.get("gcode_file") or filename),
                                    )
                                    if ftps_meta and ftps_meta.per_layer_fractions:
                                        meta.per_layer_fractions = ftps_meta.per_layer_fractions
                                        meta_source = "Bambu Cloud + 3MF"
                        if (not meta or not meta.filaments) and printer.ip_address and access_code:
                            meta = await asyncio.to_thread(
                                fetch_3mf_from_printer,
                                printer.ip_address,
                                access_code,
                                str(print_data.get("gcode_file") or filename),
                            )
                            if meta and meta.filaments:
                                meta_source = "3MF + MQTT"
                    else:
                        # Fetch .3mf metadata off the event loop via local FTPS
                        if printer.ip_address and access_code:
                            meta = await asyncio.to_thread(
                                fetch_3mf_from_printer,
                                printer.ip_address,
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
                                serial_number=printer.serial_number,
                                filename=filename,
                            )
                            if meta and meta.filaments:
                                meta_source = "Bambu Cloud + MQTT"

                    active_job, self._active_runtime = start_or_attach_print_job(
                        db=db,
                        printer=printer,
                        filename=(meta.filename if meta and meta.filename else filename),
                        task_id=task_id,
                        ams_mapping=[int(x) for x in ams_mapping if isinstance(x, (int, str)) and str(x).lstrip("-").isdigit()],
                        ams_mapping2=ams_mapping2,
                        metadata=meta,
                        total_layers=int(print_data.get("total_layer_num") or 0),
                        metadata_source=meta_source,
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
                    # Update final progress from this packet before deciding completed vs canceled
                    if print_data.get("mc_percent") is not None:
                        try:
                            active_job.progress_percent = max(
                                active_job.progress_percent, int(print_data["mc_percent"])
                            )
                        except (TypeError, ValueError):
                            pass
                    final_status = (
                        "completed"
                        if (gcode_state == "FINISH" or (gcode_state == "IDLE" and active_job.progress_percent >= 99))
                        else "canceled"
                    )
                    # Refresh Spoolman list right before deduction
                    if spoolman_client.configured:
                        try:
                            self._cached_spools = await spoolman_client.list_spools()
                        except Exception:
                            pass
                    await finalize_print_job(
                        db=db,
                        job=active_job,
                        runtime=self._active_runtime,
                        final_status=final_status,
                        spoolman_client=spoolman_client,
                        spoolman_spools=self._cached_spools,
                        swap_policy=swap_policy,
                    )
                    self._active_runtime = None

            if swap_events:
                await ws_manager.broadcast(
                    "swap_detected",
                    {"printer_id": printer.id, "slots": [ev.slot_label for ev in swap_events]},
                )
            await ws_manager.broadcast("telemetry_update", {"printer_id": printer.id})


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
