from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..schemas import SettingsOut, SettingsUpdate
from ..services.spoolman import SpoolmanClient
from .deps import get_app_setting, set_app_setting

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
async def get_settings(db: Session = Depends(get_db)):
    url = get_app_setting(db, "spoolman_url", settings.default_spoolman_url)
    policy = get_app_setting(db, "swap_policy", settings.default_swap_policy)
    health = await SpoolmanClient(url).health_check()
    return SettingsOut(
        spoolman_url=url,
        swap_policy=policy,
        spoolman_connected=health["connected"],
        spoolman_version=health["version"],
    )


@router.patch("", response_model=SettingsOut)
async def update_settings(payload: SettingsUpdate, db: Session = Depends(get_db)):
    if payload.spoolman_url is not None:
        clean_url = payload.spoolman_url.strip().rstrip("/")
        set_app_setting(db, "spoolman_url", clean_url)
        if clean_url:
            await SpoolmanClient(clean_url).ensure_rfid_extra_field()
    if payload.swap_policy is not None:
        set_app_setting(db, "swap_policy", payload.swap_policy)

    return await get_settings(db)
