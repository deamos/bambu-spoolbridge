import json
import logging
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

RFID_EXTRA_FIELD_KEY = "bambu_tray_uuid"


def normalize_hex_color(raw: Optional[str]) -> str:
    if not raw:
        return "#64748B"
    cleaned = raw.strip().lstrip("#").upper()
    if len(cleaned) == 8:
        cleaned = cleaned[:6]  # Bambu sends RRGGBBAA
    if len(cleaned) == 6:
        return f"#{cleaned}"
    return "#64748B"


def extract_rfid_tag(spool: dict[str, Any]) -> str:
    extra = spool.get("extra") or {}
    for key in (RFID_EXTRA_FIELD_KEY, "nfc_id", "tag", "rfid"):
        val = extra.get(key)
        if val:
            if isinstance(val, str):
                try:
                    parsed = json.loads(val)
                    if isinstance(parsed, str) and parsed.strip():
                        return parsed.strip().upper()
                except json.JSONDecodeError:
                    if val.strip():
                        return val.strip().strip('"').upper()
    return ""


def format_spool_display_name(spool: dict[str, Any]) -> str:
    filament = spool.get("filament") or {}
    vendor = (filament.get("vendor") or {}).get("name") or ""
    name = filament.get("name") or filament.get("material") or f"Spool #{spool.get('id')}"
    material = filament.get("material") or ""
    parts = [p for p in [vendor, name] if p]
    label = " ".join(parts)
    if material and material.lower() not in label.lower():
        label = f"{label} ({material})"
    return label


class SpoolmanError(Exception):
    pass


class SpoolmanClient:
    """Async REST client for Spoolman API v1 with safe refund (PATCH) and deduction (PUT /use)."""

    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.strip().rstrip("/")
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    def _url(self, path: str) -> str:
        return f"{self.base_url}/api/v1{path}"

    async def health_check(self) -> dict[str, Any]:
        if not self.configured:
            return {"connected": False, "version": "", "error": "Spoolman URL not configured"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(self._url("/info"))
                resp.raise_for_status()
                info = resp.json()
                return {
                    "connected": True,
                    "version": info.get("version", "unknown"),
                    "error": "",
                }
        except Exception as exc:
            return {"connected": False, "version": "", "error": str(exc)}

    async def ensure_rfid_extra_field(self) -> bool:
        """Ensure Spoolman has the `bambu_tray_uuid` extra field registered on spools."""
        if not self.configured:
            return False
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(self._url("/field/spool"))
                resp.raise_for_status()
                fields = resp.json()
                if any(f.get("key") == RFID_EXTRA_FIELD_KEY for f in fields):
                    return True
                create_resp = await client.post(
                    self._url(f"/field/spool/{RFID_EXTRA_FIELD_KEY}"),
                    json={
                        "name": "Bambu RFID Tray UUID",
                        "field_type": "text",
                        "default_value": '""',
                    },
                )
                create_resp.raise_for_status()
                return True
        except Exception as exc:
            logger.warning("Could not ensure Spoolman extra field %s: %s", RFID_EXTRA_FIELD_KEY, exc)
            return False

    async def list_spools(self, allow_archived: bool = False) -> list[dict[str, Any]]:
        if not self.configured:
            return []
        params = {"allow_archived": "true" if allow_archived else "false"}
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(self._url("/spool"), params=params)
            resp.raise_for_status()
            return resp.json()

    async def get_spool(self, spool_id: int) -> dict[str, Any]:
        if not self.configured:
            raise SpoolmanError("Spoolman URL not configured")
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(self._url(f"/spool/{spool_id}"))
            resp.raise_for_status()
            return resp.json()

    async def list_filaments(self) -> list[dict[str, Any]]:
        if not self.configured:
            return []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(self._url("/filament"))
            resp.raise_for_status()
            return resp.json()

    async def create_spool(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.configured:
            raise SpoolmanError("Spoolman URL not configured")
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self._url("/spool"), json=payload)
            resp.raise_for_status()
            return resp.json()

    async def save_rfid_tag(self, spool_id: int, tray_uuid: str) -> dict[str, Any]:
        """Persist a Bambu RFID tray_uuid into Spoolman's extra.bambu_tray_uuid field."""
        if not self.configured:
            raise SpoolmanError("Spoolman URL not configured")
        await self.ensure_rfid_extra_field()
        spool = await self.get_spool(spool_id)
        extra = dict(spool.get("extra") or {})
        extra[RFID_EXTRA_FIELD_KEY] = json.dumps(tray_uuid.strip().upper())
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.patch(self._url(f"/spool/{spool_id}"), json={"extra": extra})
            resp.raise_for_status()
            return resp.json()

    async def use_weight(self, spool_id: int, grams: float) -> dict[str, Any]:
        """Deduct positive filament weight in grams via PUT /api/v1/spool/{id}/use."""
        if not self.configured:
            raise SpoolmanError("Spoolman URL not configured")
        if grams <= 0:
            return await self.get_spool(spool_id)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.put(
                self._url(f"/spool/{spool_id}/use"),
                json={"use_weight": round(float(grams), 3)},
            )
            resp.raise_for_status()
            return resp.json()

    async def refund_weight(self, spool_id: int, grams: float) -> dict[str, Any]:
        """
        Restore filament weight to a spool via GET + PATCH used_weight.
        Spoolman's PUT /use only allows positive deductions, so refunds adjust used_weight directly.
        """
        if not self.configured:
            raise SpoolmanError("Spoolman URL not configured")
        if grams <= 0:
            return await self.get_spool(spool_id)

        spool = await self.get_spool(spool_id)
        current_used = float(spool.get("used_weight") or 0.0)
        new_used = round(max(0.0, current_used - float(grams)), 3)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.patch(
                self._url(f"/spool/{spool_id}"),
                json={"used_weight": new_used},
            )
            resp.raise_for_status()
            return resp.json()
