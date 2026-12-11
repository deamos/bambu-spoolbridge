from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AmsSlot, SwapEvent, utcnow
from ..schemas import SpoolRecommendation, SwapEventOut
from ..services.color_match import rank_spool_recommendations
from ..services.ws_manager import ws_manager
from .deps import get_spoolman_client

router = APIRouter(prefix="/api/swaps", tags=["swaps"])


@router.get("", response_model=list[SwapEventOut])
def list_swap_events(status: str = "open", db: Session = Depends(get_db)):
    q = db.query(SwapEvent)
    if status != "all":
        q = q.filter(SwapEvent.status == status)
    return q.order_by(SwapEvent.created_at.desc()).limit(100).all()


@router.get("/slot/{slot_id}/recommendations", response_model=list[SpoolRecommendation])
async def get_slot_recommendations(slot_id: int, db: Session = Depends(get_db)):
    slot = db.query(AmsSlot).filter(AmsSlot.id == slot_id).first()
    if not slot:
        raise HTTPException(status_code=404, detail="AMS slot not found")

    spoolman = get_spoolman_client(db)
    if not spoolman.configured:
        return []

    try:
        spools = await spoolman.list_spools()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Spoolman error: {exc}")

    return rank_spool_recommendations(
        spools=spools,
        detected_material=slot.tray_type,
        detected_color=slot.tray_color,
        detected_tray_uuid=slot.tray_uuid,
        detected_sub_brands=slot.tray_sub_brands,
    )


@router.post("/{event_id}/dismiss", response_model=SwapEventOut)
async def dismiss_swap_event(event_id: int, db: Session = Depends(get_db)):
    ev = db.query(SwapEvent).filter(SwapEvent.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Swap event not found")
    ev.status = "dismissed"
    ev.resolved_at = utcnow()
    slot = db.query(AmsSlot).filter(AmsSlot.id == ev.slot_id).first()
    if slot and slot.mapping_status == "swap_detected":
        slot.mapping_status = "unmapped"
        slot.swap_reason = ""
    db.commit()
    db.refresh(ev)
    await ws_manager.broadcast("swap_resolved", {"event_id": ev.id, "slot_id": ev.slot_id})
    return ev
