import asyncio
import socket
import ssl
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..database import get_db
from ..models import AmsSlot, AmsUnit, Printer, SwapEvent, utcnow
from ..schemas import AmsSlotOut, PrinterCreate, PrinterOut, PrinterUpdate, SlotAssignRequest
from ..services.bambu_cloud import (
    BambuCloudClient,
    get_cloud_credentials,
    get_cloud_mqtt_host,
    update_cloud_uid,
)
from ..services.bambu_mqtt import mqtt_manager
from ..services.spoolman import format_spool_display_name
from ..services.swap_engine import sync_printer_ams_telemetry
from ..services.ws_manager import ws_manager
from .deps import get_spoolman_client

router = APIRouter(prefix="/api/printers", tags=["printers"])


def _load_printer(db: Session, printer_id: int) -> Printer:
    printer = (
        db.query(Printer)
        .options(joinedload(Printer.ams_units).joinedload(AmsUnit.slots))
        .filter(Printer.id == printer_id)
        .first()
    )
    if not printer:
        raise HTTPException(status_code=404, detail="Printer not found")
    return printer


@router.get("", response_model=list[PrinterOut])
def list_printers(db: Session = Depends(get_db)):
    return (
        db.query(Printer)
        .options(joinedload(Printer.ams_units).joinedload(AmsUnit.slots))
        .order_by(Printer.id.asc())
        .all()
    )


@router.post("", response_model=PrinterOut, status_code=201)
async def create_printer(payload: PrinterCreate, db: Session = Depends(get_db)):
    existing = db.query(Printer).filter(Printer.serial_number == payload.serial_number.strip()).first()
    if existing:
        raise HTTPException(status_code=409, detail="A printer with this serial number already exists")

    printer = Printer(
        name=payload.name.strip(),
        model=payload.model.strip(),
        connection_mode=payload.connection_mode,
        ip_address=payload.ip_address.strip(),
        serial_number=payload.serial_number.strip(),
        access_code_enc=settings.encrypt_secret(payload.access_code.strip()) if payload.access_code.strip() else "",
        enabled=payload.enabled,
        is_simulated=payload.is_simulated,
    )
    db.add(printer)
    db.commit()
    db.refresh(printer)

    if printer.enabled and not printer.is_simulated:
        mqtt_manager.start_printer(printer.id)

    await ws_manager.broadcast("printers_changed", {"printer_id": printer.id})
    return _load_printer(db, printer.id)


@router.patch("/{printer_id}", response_model=PrinterOut)
async def update_printer(printer_id: int, payload: PrinterUpdate, db: Session = Depends(get_db)):
    printer = _load_printer(db, printer_id)
    if payload.name is not None:
        printer.name = payload.name.strip()
    if payload.model is not None:
        printer.model = payload.model.strip()
    if payload.connection_mode is not None:
        printer.connection_mode = payload.connection_mode
    if payload.ip_address is not None:
        printer.ip_address = payload.ip_address.strip()
    if payload.access_code is not None and payload.access_code.strip():
        printer.access_code_enc = settings.encrypt_secret(payload.access_code.strip())
    if payload.enabled is not None:
        printer.enabled = payload.enabled

    db.commit()
    if printer.enabled and not printer.is_simulated:
        mqtt_manager.start_printer(printer.id)
    else:
        mqtt_manager.stop_printer(printer.id)

    await ws_manager.broadcast("printers_changed", {"printer_id": printer.id})
    return _load_printer(db, printer.id)


@router.delete("/{printer_id}", status_code=204)
async def delete_printer(printer_id: int, db: Session = Depends(get_db)):
    printer = db.query(Printer).filter(Printer.id == printer_id).first()
    if not printer:
        raise HTTPException(status_code=404, detail="Printer not found")
    mqtt_manager.stop_printer(printer_id)
    db.delete(printer)
    db.commit()
    await ws_manager.broadcast("printers_changed", {"printer_id": printer_id})


@router.post("/{printer_id}/test-connection")
async def test_printer_connection(printer_id: int, db: Session = Depends(get_db)):
    printer = _load_printer(db, printer_id)
    if printer.is_simulated:
        return {"reachable": True, "mqtt_tls_ok": True, "detail": "Simulated demo printer online"}

    if (printer.connection_mode or "lan").lower() == "cloud":
        creds = get_cloud_credentials(db)
        if not creds["access_token"]:
            return {
                "reachable": False,
                "mqtt_tls_ok": False,
                "detail": "Bambu Cloud account not signed in. Sign in under Settings → Bambu Cloud.",
            }
        uid = creds["uid"]
        if not uid:
            uid = await BambuCloudClient(region=creds["region"]).fetch_user_uid(creds["access_token"])
            if uid:
                update_cloud_uid(db, uid)
                mqtt_manager.restart_cloud_printers()
        if not uid:
            return {
                "reachable": False,
                "mqtt_tls_ok": False,
                "detail": "Signed in to Bambu Cloud, but Bambu User ID (uid) could not be auto-detected. Enter your numeric UID under Settings → Bambu Cloud.",
            }
        broker_host = get_cloud_mqtt_host(creds["region"])

        def _probe_cloud_tls() -> None:
            ctx = ssl.create_default_context()
            with socket.create_connection((broker_host, 8883), timeout=5.0) as sock:
                with ctx.wrap_socket(sock, server_hostname=broker_host):
                    return

        try:
            await asyncio.to_thread(_probe_cloud_tls)
            return {
                "reachable": True,
                "mqtt_tls_ok": True,
                "detail": f"Bambu Cloud TLS MQTT reachable on {broker_host}:8883 (u_{uid})",
            }
        except Exception as exc:
            return {"reachable": False, "mqtt_tls_ok": False, "detail": str(exc)}

    def _probe_lan_tls() -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((printer.ip_address, 8883), timeout=5.0) as sock:
            with ctx.wrap_socket(sock, server_hostname=printer.ip_address):
                return

    try:
        await asyncio.to_thread(_probe_lan_tls)
        return {"reachable": True, "mqtt_tls_ok": True, "detail": f"TLS MQTT reachable on {printer.ip_address}:8883"}
    except Exception as exc:
        return {"reachable": False, "mqtt_tls_ok": False, "detail": str(exc)}


@router.put("/{printer_id}/slots/{slot_id}/assign", response_model=AmsSlotOut)
async def assign_slot_to_spool(
    printer_id: int,
    slot_id: int,
    req: SlotAssignRequest,
    db: Session = Depends(get_db),
):
    slot = (
        db.query(AmsSlot)
        .filter(AmsSlot.id == slot_id, AmsSlot.printer_id == printer_id)
        .first()
    )
    if not slot:
        raise HTTPException(status_code=404, detail="AMS slot not found")

    if req.spoolman_spool_id is None:
        slot.spoolman_spool_id = None
        slot.spoolman_spool_name = ""
        slot.spoolman_remaining_g = None
        slot.spoolman_initial_g = None
        slot.mapping_status = "unmapped"
        slot.swap_reason = ""
        db.commit()
        db.refresh(slot)
        await ws_manager.broadcast("slot_updated", {"printer_id": printer_id, "slot_id": slot.id})
        return slot

    spoolman = get_spoolman_client(db)
    spool: Optional[dict] = None
    if spoolman.configured:
        try:
            spool = await spoolman.get_spool(req.spoolman_spool_id)
            if req.save_rfid_tag and slot.is_rfid and slot.tray_uuid:
                await spoolman.save_rfid_tag(req.spoolman_spool_id, slot.tray_uuid)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Spoolman error: {exc}")

    if spool:
        fil = spool.get("filament") or {}
        init_g = float(spool.get("initial_weight") or fil.get("weight") or 1000.0)
        rem_g = float(
            spool.get("remaining_weight")
            if spool.get("remaining_weight") is not None
            else max(0.0, init_g - float(spool.get("used_weight") or 0.0))
        )
        slot.spoolman_spool_id = int(spool["id"])
        slot.spoolman_spool_name = format_spool_display_name(spool)
        slot.spoolman_remaining_g = round(rem_g, 1)
        slot.spoolman_initial_g = round(init_g, 1)
    else:
        slot.spoolman_spool_id = req.spoolman_spool_id
        slot.spoolman_spool_name = f"Spool #{req.spoolman_spool_id}"

    slot.mapping_status = "linked"
    slot.swap_reason = ""

    # Resolve any open swap events on this slot
    open_events = (
        db.query(SwapEvent)
        .filter(SwapEvent.slot_id == slot.id, SwapEvent.status == "open")
        .all()
    )
    for ev in open_events:
        ev.status = "resolved"
        ev.resolved_spool_id = slot.spoolman_spool_id
        ev.resolved_at = utcnow()

    db.commit()
    db.refresh(slot)
    await ws_manager.broadcast("slot_updated", {"printer_id": printer_id, "slot_id": slot.id})
    return slot


@router.post("/demo/seed", response_model=PrinterOut)
async def seed_demo_multi_ams_printer(db: Session = Depends(get_db)):
    """
    Create or refresh a realistic 10-spool multi-AMS demo printer (2× AMS 2 Pro + AMS HT + External Spool)
    for testing dynamic 1–24+ spool layouts and swap workflows without a live printer.
    """
    serial = "DEMO01X1C00001"
    printer = db.query(Printer).filter(Printer.serial_number == serial).first()
    if not printer:
        printer = Printer(
            name="Bambu Lab X1-Carbon (Demo)",
            model="X1-Carbon",
            ip_address="192.168.1.50",
            serial_number=serial,
            access_code_enc=settings.encrypt_secret("DEMO1234"),
            enabled=True,
            is_simulated=True,
            connected=True,
            gcode_state="RUNNING",
            nozzle_temp=220.0,
            bed_temp=60.0,
            chamber_temp=42.0,
            active_tray_id=4,
            last_seen=utcnow(),
        )
        db.add(printer)
        db.flush()

    demo_payload = {
        "ams": {
            "tray_exist_bits": "ff",
            "ams": [
                {
                    "id": "0",
                    "hw_ver": "AMS 2 Pro",
                    "humidity": "2",
                    "temp": "26.5",
                    "tray": [
                        {"id": "0", "tray_uuid": "A1000000000000000000000000000001", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Matte", "tray_color": "F8FAFCFF", "remain": 74},
                        {"id": "1", "tray_uuid": "A2000000000000000000000000000002", "tray_type": "PETG-HF", "tray_sub_brands": "Bambu PETG-HF", "tray_color": "2563EBFF", "remain": 58},
                        {"id": "2", "tray_uuid": "4F8A9C2D1100000000000000000092C1", "tray_type": "PETG-HF", "tray_sub_brands": "Bambu PETG-HF", "tray_color": "F97316FF", "remain": 100},
                        {"id": "3", "tray_uuid": "A4000000000000000000000000000004", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Matte", "tray_color": "334155FF", "remain": 41},
                    ],
                },
                {
                    "id": "1",
                    "hw_ver": "AMS 2 Pro",
                    "humidity": "2",
                    "temp": "25.8",
                    "tray": [
                        {"id": "0", "tray_uuid": "B1000000000000000000000000000005", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Basic", "tray_color": "10B981FF", "remain": 89},
                        {"id": "1", "tray_uuid": "", "tray_type": "PLA", "tray_sub_brands": "Polymaker Silk Gold", "tray_color": "EAB308FF", "remain": 62},
                        {"id": "2", "tray_uuid": "B3000000000000000000000000000007", "tray_type": "PLA", "tray_sub_brands": "Bambu PLA Basic", "tray_color": "DC2626FF", "remain": 95},
                        {"id": "3", "tray_uuid": "", "tray_type": "PETG", "tray_sub_brands": "eSUN PETG Gray", "tray_color": "64748BFF", "remain": 21},
                    ],
                },
                {
                    "id": "128",
                    "hw_ver": "AMS HT",
                    "humidity": "1",
                    "temp": "65.0",
                    "dry_time": 180,
                    "dry_temp": 65.0,
                    "tray": [
                        {"id": "0", "tray_uuid": "C1000000000000000000000000000009", "tray_type": "PA6-CF", "tray_sub_brands": "Bambu PA6-CF", "tray_color": "1E293BFF", "remain": 46},
                    ],
                },
            ],
        },
        "vt_tray": {
            "id": "254",
            "tray_uuid": "",
            "tray_type": "TPU",
            "tray_sub_brands": "Bambu TPU 95A",
            "tray_color": "CBD5E1FF",
            "remain": 62,
        },
    }

    spoolman = get_spoolman_client(db)
    spools = []
    if spoolman.configured:
        try:
            spools = await spoolman.list_spools()
        except Exception:
            spools = []

    sync_printer_ams_telemetry(db, printer, demo_payload, spools)
    db.commit()
    await ws_manager.broadcast("printers_changed", {"printer_id": printer.id})
    return _load_printer(db, printer.id)
