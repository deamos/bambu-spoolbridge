from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting
from ..services.spoolman import SpoolmanClient


def get_app_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row and row.value else default


def set_app_setting(db: Session, key: str, value: str) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()


def get_spoolman_client(db: Session) -> SpoolmanClient:
    url = get_app_setting(db, "spoolman_url", settings.default_spoolman_url)
    return SpoolmanClient(url)
