from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..database import get_db
from ..models import AmsUnit, Printer
from ..schemas import (
    BambuCloudDeviceOut,
    BambuCloudImportRequest,
    BambuCloudLoginRequest,
    BambuCloudLoginResponse,
    BambuCloudStatusOut,
    BambuCloudUidUpdateRequest,
    BambuCloudVerifyRequest,
    PrinterOut,
)
from ..services.bambu_cloud import (
    BambuCloudClient,
    clear_cloud_credentials,
    get_cloud_credentials,
    get_cloud_mqtt_host,
    save_cloud_credentials,
    update_cloud_uid,
)
from ..services.bambu_mqtt import mqtt_manager
from ..services.ws_manager import ws_manager

router = APIRouter(prefix="/api/bambu-cloud", tags=["bambu-cloud"])


def _build_status(db: Session) -> BambuCloudStatusOut:
    creds = get_cloud_credentials(db)
    connected = bool(creds["access_token"])
    region = creds["region"]
    return BambuCloudStatusOut(
        connected=connected,
        email=creds["email"] if connected else "",
        uid=creds["uid"] if connected else "",
        region=region,
        mqtt_host=get_cloud_mqtt_host(region),
    )


@router.get("/status", response_model=BambuCloudStatusOut)
async def get_bambu_cloud_status(db: Session = Depends(get_db)):
    creds = get_cloud_credentials(db)
    if creds["access_token"] and not creds["uid"]:
        client = BambuCloudClient(region=creds["region"])
        resolved_uid = await client.fetch_user_uid(creds["access_token"])
        if resolved_uid:
            update_cloud_uid(db, resolved_uid)
            mqtt_manager.restart_cloud_printers()
    return _build_status(db)


@router.patch("/uid", response_model=BambuCloudStatusOut)
async def set_bambu_cloud_uid(payload: BambuCloudUidUpdateRequest, db: Session = Depends(get_db)):
    creds = get_cloud_credentials(db)
    if not creds["access_token"]:
        raise HTTPException(status_code=401, detail="Not signed in to Bambu Cloud")
    update_cloud_uid(db, payload.uid)
    mqtt_manager.restart_cloud_printers()
    await ws_manager.broadcast("bambu_cloud_changed", {"connected": True})
    return _build_status(db)


@router.post("/login", response_model=BambuCloudLoginResponse)
async def bambu_cloud_login(payload: BambuCloudLoginRequest, db: Session = Depends(get_db)):
    client = BambuCloudClient(region=payload.region)
    result = await client.login(payload.email, payload.password)
    status = result.get("status", "unknown_error")

    if status == "success":
        save_cloud_credentials(
            db=db,
            email=payload.email,
            region=payload.region,
            access_token=result["access_token"],
            uid=result.get("uid", ""),
        )
        mqtt_manager.restart_cloud_printers()
        await ws_manager.broadcast("bambu_cloud_changed", {"connected": True})
        return BambuCloudLoginResponse(
            status="success",
            detail=result.get("detail", "Signed in to Bambu Cloud"),
            account=_build_status(db),
        )

    return BambuCloudLoginResponse(
        status=status,
        detail=result.get("detail", ""),
        tfa_key=result.get("tfa_key"),
    )


@router.post("/verify", response_model=BambuCloudLoginResponse)
async def bambu_cloud_verify(payload: BambuCloudVerifyRequest, db: Session = Depends(get_db)):
    client = BambuCloudClient(region=payload.region)
    result = await client.verify_code(
        email=payload.email,
        code=payload.code,
        tfa_key=payload.tfa_key,
    )
    status = result.get("status", "unknown_error")

    if status == "success":
        save_cloud_credentials(
            db=db,
            email=payload.email,
            region=payload.region,
            access_token=result["access_token"],
            uid=result.get("uid", ""),
        )
        mqtt_manager.restart_cloud_printers()
        await ws_manager.broadcast("bambu_cloud_changed", {"connected": True})
        return BambuCloudLoginResponse(
            status="success",
            detail=result.get("detail", "Signed in to Bambu Cloud"),
            account=_build_status(db),
        )

    return BambuCloudLoginResponse(
        status=status,
        detail=result.get("detail", "Verification failed"),
    )


@router.post("/logout", response_model=BambuCloudStatusOut)
async def bambu_cloud_logout(db: Session = Depends(get_db)):
    clear_cloud_credentials(db)
    mqtt_manager.restart_cloud_printers()
    await ws_manager.broadcast("bambu_cloud_changed", {"connected": False})
    return _build_status(db)


@router.get("/devices", response_model=list[BambuCloudDeviceOut])
async def list_bambu_cloud_devices(db: Session = Depends(get_db)):
    creds = get_cloud_credentials(db)
    if not creds["access_token"]:
        raise HTTPException(status_code=401, detail="Not signed in to Bambu Cloud")

    client = BambuCloudClient(region=creds["region"])
    try:
        devices = await client.get_bound_devices(creds["access_token"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch Bambu Cloud devices: {exc}")

    existing_by_serial = {p.serial_number: p.id for p in db.query(Printer).all()}
    return [
        BambuCloudDeviceOut(
            serial_number=d["serial_number"],
            name=d["name"],
            model=d["model"],
            online=d["online"],
            print_status=d["print_status"],
            already_added=d["serial_number"] in existing_by_serial,
            existing_printer_id=existing_by_serial.get(d["serial_number"]),
        )
        for d in devices
    ]


@router.post("/import", response_model=list[PrinterOut])
async def import_bambu_cloud_devices(payload: BambuCloudImportRequest, db: Session = Depends(get_db)):
    creds = get_cloud_credentials(db)
    if not creds["access_token"]:
        raise HTTPException(status_code=401, detail="Not signed in to Bambu Cloud")

    client = BambuCloudClient(region=creds["region"])
    try:
        devices = await client.get_bound_devices(creds["access_token"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch Bambu Cloud devices: {exc}")

    wanted = {s.strip() for s in payload.serial_numbers if s.strip()}
    imported_ids: list[int] = []

    for dev in devices:
        serial = dev["serial_number"]
        if wanted and serial not in wanted:
            continue

        existing = db.query(Printer).filter(Printer.serial_number == serial).first()
        if existing:
            # Update access code if missing and switch to cloud if requested explicitly
            if not existing.access_code_enc and dev.get("access_code"):
                existing.access_code_enc = settings.encrypt_secret(dev["access_code"])
            existing.connection_mode = "cloud"
            db.commit()
            imported_ids.append(existing.id)
            if existing.enabled and not existing.is_simulated:
                mqtt_manager.start_printer(existing.id)
            continue

        printer = Printer(
            name=dev["name"],
            model=dev["model"],
            connection_mode="cloud",
            ip_address="",
            serial_number=serial,
            access_code_enc=settings.encrypt_secret(dev["access_code"]) if dev.get("access_code") else "",
            enabled=True,
            is_simulated=False,
        )
        db.add(printer)
        db.commit()
        db.refresh(printer)
        imported_ids.append(printer.id)
        mqtt_manager.start_printer(printer.id)

    await ws_manager.broadcast("printers_changed", {"imported_ids": imported_ids})
    if not imported_ids:
        return []
    return (
        db.query(Printer)
        .options(joinedload(Printer.ams_units).joinedload(AmsUnit.slots))
        .filter(Printer.id.in_(imported_ids))
        .order_by(Printer.id.asc())
        .all()
    )
