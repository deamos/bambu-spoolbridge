import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import CreateSpoolRequest
from ..services.spoolman import RFID_EXTRA_FIELD_KEY, extract_rfid_tag, format_spool_display_name, normalize_hex_color
from .deps import get_spoolman_client

router = APIRouter(prefix="/api/spoolman", tags=["spoolman"])


@router.get("/health")
async def spoolman_health(db: Session = Depends(get_db)):
    client = get_spoolman_client(db)
    return await client.health_check()


@router.get("/spools")
async def list_spoolman_spools(allow_archived: bool = False, db: Session = Depends(get_db)):
    client = get_spoolman_client(db)
    if not client.configured:
        return []
    try:
        spools = await client.list_spools(allow_archived=allow_archived)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Spoolman unreachable: {exc}")

    enriched = []
    for s in spools:
        fil = s.get("filament") or {}
        init_g = float(s.get("initial_weight") or fil.get("weight") or 1000.0)
        rem_g = float(
            s.get("remaining_weight")
            if s.get("remaining_weight") is not None
            else max(0.0, init_g - float(s.get("used_weight") or 0.0))
        )
        enriched.append(
            {
                "id": int(s["id"]),
                "display_name": format_spool_display_name(s),
                "vendor": (fil.get("vendor") or {}).get("name") or "",
                "material": fil.get("material") or "Unknown",
                "color_hex": normalize_hex_color(fil.get("color_hex")),
                "initial_weight": round(init_g, 1),
                "remaining_weight": round(rem_g, 1),
                "used_weight": round(float(s.get("used_weight") or 0.0), 1),
                "density": float(fil.get("density") or 1.24),
                "diameter": float(fil.get("diameter") or 1.75),
                "location": s.get("location") or "",
                "archived": bool(s.get("archived")),
                "rfid_tag": extract_rfid_tag(s),
            }
        )
    return enriched


@router.get("/filaments")
async def list_spoolman_filaments(db: Session = Depends(get_db)):
    client = get_spoolman_client(db)
    if not client.configured:
        return []
    try:
        return await client.list_filaments()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Spoolman unreachable: {exc}")


@router.post("/spools", status_code=201)
async def create_spoolman_spool(req: CreateSpoolRequest, db: Session = Depends(get_db)):
    client = get_spoolman_client(db)
    if not client.configured:
        raise HTTPException(status_code=400, detail="Spoolman URL not configured")

    payload: dict = {"filament_id": req.filament_id}
    if req.initial_weight is not None:
        payload["initial_weight"] = req.initial_weight
    if req.remaining_weight is not None:
        payload["remaining_weight"] = req.remaining_weight
    if req.location:
        payload["location"] = req.location
    if req.lot_nr:
        payload["lot_nr"] = req.lot_nr
    if req.comment:
        payload["comment"] = req.comment
    if req.bambu_tray_uuid:
        await client.ensure_rfid_extra_field()
        payload["extra"] = {RFID_EXTRA_FIELD_KEY: json.dumps(req.bambu_tray_uuid.strip().upper())}

    try:
        return await client.create_spool(payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to create spool in Spoolman: {exc}")
