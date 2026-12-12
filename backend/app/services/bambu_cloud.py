import base64
import json
import logging
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting
from .spoolman import normalize_hex_color
from .threemf_parser import SliceFilamentUsage, ThreeMFMetadata

logger = logging.getLogger(__name__)

CLOUD_REGIONS: dict[str, dict[str, str]] = {
    "global": {
        "api_base": "https://api.bambulab.com",
        "mqtt_host": "us.mqtt.bambulab.com",
    },
    "cn": {
        "api_base": "https://api.bambulab.cn",
        "mqtt_host": "cn.mqtt.bambulab.com",
    },
}

BAMBU_CLOUD_HEADERS: dict[str, str] = {
    "User-Agent": "bambu-spoolbridge/1.0.0",
    "X-BBL-Client-Name": "bambu-spoolbridge",
    "X-BBL-Client-Type": "homeautomation",
    "X-BBL-Client-Version": "1.0.0",
    "X-BBL-Language": "en-US",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

SETTING_CLOUD_EMAIL = "bambu_cloud_email"
SETTING_CLOUD_REGION = "bambu_cloud_region"
SETTING_CLOUD_UID = "bambu_cloud_uid"
SETTING_CLOUD_TOKEN_ENC = "bambu_cloud_access_token_enc"


def normalize_region(region: Optional[str]) -> str:
    val = (region or "global").strip().lower()
    if val in ("cn", "china"):
        return "cn"
    return "global"


def get_cloud_api_base(region: Optional[str] = "global") -> str:
    return CLOUD_REGIONS[normalize_region(region)]["api_base"]


def get_cloud_mqtt_host(region: Optional[str] = "global") -> str:
    return CLOUD_REGIONS[normalize_region(region)]["mqtt_host"]


def _normalize_uid_value(raw: Any) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    if s.startswith("u_"):
        s = s[2:].strip()
    return s


def extract_uid_from_dict(data: Any) -> str:
    """Extract Bambu numeric/string user ID from a JSON response dict (top-level or nested)."""
    if not isinstance(data, dict):
        return ""
    for key in ("username", "uid", "uidStr", "user_id", "userId", "preferred_username"):
        val = _normalize_uid_value(data.get(key))
        if val:
            return val
    for nested_key in ("data", "user", "profile"):
        nested = data.get(nested_key)
        if isinstance(nested, dict):
            val = extract_uid_from_dict(nested)
            if val:
                return val
    return ""


def extract_uid_from_jwt(token: str) -> str:
    """Decode JWT payload without signature verification to extract Bambu user ID."""
    if not token or token.count(".") < 2:
        return ""
    payload_b64 = token.split(".")[1]
    padding = "=" * (-len(payload_b64) % 4)
    decoded: Optional[bytes] = None
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            decoded = decoder(payload_b64 + padding)
            break
        except Exception:
            continue
    if not decoded:
        return ""
    try:
        payload = json.loads(decoded.decode("utf-8"))
    except Exception:
        return ""
    uid = extract_uid_from_dict(payload)
    if not uid and isinstance(payload, dict):
        uid = _normalize_uid_value(payload.get("sub"))
    if not uid and isinstance(payload, dict):
        logger.warning("Bambu Cloud JWT decoded but no UID claim found; keys=%s", list(payload.keys()))
    return uid


def _get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row and row.value else default


def _set_setting(db: Session, key: str, value: str) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def get_cloud_credentials(db: Session) -> dict[str, str]:
    email = _get_setting(db, SETTING_CLOUD_EMAIL, "")
    region = normalize_region(_get_setting(db, SETTING_CLOUD_REGION, "global"))
    uid = _get_setting(db, SETTING_CLOUD_UID, "")
    token_enc = _get_setting(db, SETTING_CLOUD_TOKEN_ENC, "")
    access_token = ""
    if token_enc:
        try:
            access_token = settings.decrypt_secret(token_enc)
        except Exception:
            logger.warning("Failed to decrypt stored Bambu Cloud token")
            access_token = ""
    return {
        "email": email,
        "region": region,
        "uid": uid,
        "access_token": access_token,
    }


def save_cloud_credentials(
    db: Session,
    email: str,
    region: str,
    access_token: str,
    uid: str,
) -> None:
    _set_setting(db, SETTING_CLOUD_EMAIL, email.strip())
    _set_setting(db, SETTING_CLOUD_REGION, normalize_region(region))
    _set_setting(db, SETTING_CLOUD_UID, _normalize_uid_value(uid))
    _set_setting(db, SETTING_CLOUD_TOKEN_ENC, settings.encrypt_secret(access_token.strip()))
    db.commit()


def update_cloud_uid(db: Session, uid: str) -> str:
    clean = _normalize_uid_value(uid)
    _set_setting(db, SETTING_CLOUD_UID, clean)
    db.commit()
    return clean


def clear_cloud_credentials(db: Session) -> None:
    for key in (SETTING_CLOUD_EMAIL, SETTING_CLOUD_REGION, SETTING_CLOUD_UID, SETTING_CLOUD_TOKEN_ENC):
        row = db.query(AppSetting).filter(AppSetting.key == key).first()
        if row:
            row.value = ""
    db.commit()


class BambuCloudClient:
    """Async HTTP client for Bambu Lab Cloud authentication, device discovery, and task metadata."""

    def __init__(self, region: str = "global", timeout: float = 15.0) -> None:
        self.region = normalize_region(region)
        self.api_base = get_cloud_api_base(self.region)
        self.timeout = timeout

    def _headers(self, access_token: Optional[str] = None, json_body: bool = False) -> dict[str, str]:
        headers = {k: v for k, v in BAMBU_CLOUD_HEADERS.items() if json_body or k.lower() != "content-type"}
        headers["Accept-Encoding"] = "gzip, deflate"
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        return headers

    async def send_verification_code(self, email: str) -> bool:
        url = f"{self.api_base}/v1/user-service/user/sendemail/code"
        payload = {"email": email.strip(), "type": "codeLogin"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, headers=self._headers(json_body=True), json=payload)
                if resp.status_code == 200:
                    return True
                logger.warning("Bambu Cloud sendemail/code failed: %s %s", resp.status_code, resp.text[:200])
                return False
        except Exception as exc:
            logger.warning("Bambu Cloud sendemail/code error: %s", exc)
            return False

    async def fetch_user_uid(self, access_token: str, login_data: Optional[dict[str, Any]] = None) -> str:
        # 1. Check login response JSON directly
        if login_data:
            uid = extract_uid_from_dict(login_data)
            if uid:
                return uid

        # 2. Check JWT claims (fast, no extra network call)
        jwt_uid = extract_uid_from_jwt(access_token)
        if jwt_uid:
            return jwt_uid

        # 3. Query Bambu Cloud profile/preference endpoints
        endpoints = (
            f"{self.api_base}/v1/design-user-service/my/preference",
            f"{self.api_base}/v1/design-user-service/my/profile",
            f"{self.api_base}/v1/user-service/my/profile",
        )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for url in endpoints:
                try:
                    resp = await client.get(url, headers=self._headers(access_token))
                    if resp.status_code == 200:
                        uid = extract_uid_from_dict(resp.json())
                        if uid:
                            return uid
                        logger.warning("Bambu Cloud %s returned 200 without uid", url)
                    else:
                        logger.warning("Bambu Cloud %s returned HTTP %s", url, resp.status_code)
                except Exception as exc:
                    logger.warning("Bambu Cloud %s lookup failed: %s", url, exc)
        return ""

    async def login(self, email: str, password: str) -> dict[str, Any]:
        url = f"{self.api_base}/v1/user-service/user/login"
        payload = {"account": email.strip(), "password": password}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, headers=self._headers(json_body=True), json=payload)
        except httpx.HTTPError as exc:
            return {"status": "network_error", "detail": f"Could not reach Bambu Cloud: {exc}"}

        if resp.status_code != 200:
            detail = "Invalid email or password"
            try:
                body = resp.json()
                detail = body.get("message") or body.get("error") or detail
            except Exception:
                pass
            return {"status": "bad_credentials", "detail": detail}

        try:
            data = resp.json()
        except ValueError:
            return {"status": "unknown_error", "detail": "Invalid response from Bambu Cloud"}

        access_token = data.get("accessToken")
        if access_token:
            uid = await self.fetch_user_uid(access_token, login_data=data)
            return {
                "status": "success",
                "access_token": access_token,
                "uid": uid,
                "detail": "Signed in to Bambu Cloud",
            }

        login_type = data.get("loginType")
        if login_type == "verifyCode":
            sent = await self.send_verification_code(email)
            if sent:
                return {
                    "status": "needs_verification_code",
                    "detail": "Verification code sent to your email. Enter the 6-digit code to finish signing in.",
                }
            return {
                "status": "network_error",
                "detail": "Bambu Cloud requested email verification, but sending the code failed.",
            }

        if login_type == "tfa":
            return {
                "status": "needs_tfa",
                "tfa_key": data.get("tfaKey") or "",
                "detail": "Two-factor authentication code required.",
            }

        return {
            "status": "unknown_error",
            "detail": data.get("message") or "Unexpected login response from Bambu Cloud",
        }

    async def verify_code(
        self,
        email: str,
        code: str,
        tfa_key: Optional[str] = None,
    ) -> dict[str, Any]:
        if tfa_key:
            url = f"{self.api_base}/v1/user-service/user/login"
            payload: dict[str, Any] = {"tfaKey": tfa_key, "tfaCode": code.strip()}
        else:
            url = f"{self.api_base}/v1/user-service/user/login"
            payload = {"account": email.strip(), "code": code.strip()}

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, headers=self._headers(json_body=True), json=payload)
        except httpx.HTTPError as exc:
            return {"status": "network_error", "detail": f"Could not reach Bambu Cloud: {exc}"}

        if resp.status_code != 200:
            detail = "Invalid or expired verification code"
            try:
                body = resp.json()
                detail = body.get("message") or body.get("error") or detail
            except Exception:
                pass
            return {"status": "bad_credentials", "detail": detail}

        try:
            data = resp.json()
        except ValueError:
            return {"status": "unknown_error", "detail": "Invalid response from Bambu Cloud"}

        access_token = data.get("accessToken")
        if not access_token:
            return {
                "status": "bad_credentials",
                "detail": data.get("message") or "Verification failed — no access token returned",
            }

        uid = await self.fetch_user_uid(access_token, login_data=data)
        return {
            "status": "success",
            "access_token": access_token,
            "uid": uid,
            "detail": "Signed in to Bambu Cloud",
        }

    async def get_bound_devices(self, access_token: str) -> list[dict[str, Any]]:
        url = f"{self.api_base}/v1/iot-service/api/user/bind"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(url, headers=self._headers(access_token))
            resp.raise_for_status()
            data = resp.json()

        raw_devices = data.get("devices") or []
        devices: list[dict[str, Any]] = []
        for dev in raw_devices:
            dev_id = str(dev.get("dev_id") or "").strip()
            if not dev_id:
                continue
            model_name = (
                str(dev.get("dev_product_name") or "").strip()
                or str(dev.get("dev_model_name") or "").strip()
                or "Bambu Lab Printer"
            )
            if not model_name.lower().startswith("bambu"):
                model_name = f"Bambu Lab {model_name}"
            devices.append(
                {
                    "serial_number": dev_id,
                    "name": str(dev.get("name") or dev_id).strip(),
                    "model": model_name,
                    "access_code": str(dev.get("dev_access_code") or "").strip(),
                    "online": bool(dev.get("online", False)),
                    "print_status": str(dev.get("print_status") or "IDLE").upper(),
                }
            )
        return devices

    async def get_task_metadata(
        self,
        access_token: str,
        task_id: str,
        serial_number: str,
        filename: str = "CloudPrint.3mf",
    ) -> Optional[ThreeMFMetadata]:
        """
        Fetch cloud print task weights, filament breakdown, and cover image from Bambu Cloud,
        following the same endpoints as Miquelsn/bambulab-spoolman.
        """
        if not access_token:
            return None

        job_id: Optional[Any] = None
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            if task_id and str(task_id) != "0":
                try:
                    task_resp = await client.get(
                        f"{self.api_base}/v1/iot-service/api/user/task/{task_id}",
                        headers=self._headers(access_token),
                    )
                    if task_resp.status_code == 200:
                        job_id = task_resp.json().get("job_id")
                except Exception as exc:
                    logger.debug("Bambu Cloud task lookup failed for %s: %s", task_id, exc)

            try:
                params: dict[str, Any] = {"limit": 10}
                if serial_number:
                    params["deviceId"] = serial_number
                tasks_resp = await client.get(
                    f"{self.api_base}/v1/user-service/my/tasks",
                    headers=self._headers(access_token),
                    params=params,
                )
                if tasks_resp.status_code != 200:
                    return None
                hits = tasks_resp.json().get("hits") or []
            except Exception as exc:
                logger.warning("Bambu Cloud my/tasks lookup failed: %s", exc)
                return None

            selected_hit: Optional[dict[str, Any]] = None
            if job_id is not None:
                for hit in hits:
                    if str(hit.get("id")) == str(job_id):
                        selected_hit = hit
                        break
            if selected_hit is None and hits:
                # Fallback to most recent task for this device
                for hit in hits:
                    if not serial_number or str(hit.get("deviceId") or "") == serial_number:
                        selected_hit = hit
                        break

            if not selected_hit:
                return None

            meta = parse_cloud_task_to_metadata(selected_hit, fallback_filename=filename)

            # Optionally fetch cover image as base64 data URI for offline/consistent rendering
            cover_url = str(selected_hit.get("cover") or "").strip()
            if cover_url and cover_url.startswith(("http://", "https://")):
                try:
                    img_resp = await client.get(cover_url, timeout=8.0)
                    if img_resp.status_code == 200 and img_resp.content:
                        ctype = img_resp.headers.get("content-type", "image/png").split(";")[0]
                        b64 = base64.b64encode(img_resp.content).decode("ascii")
                        meta.thumbnail_base64 = f"data:{ctype};base64,{b64}"
                except Exception:
                    pass

            return meta


def parse_cloud_task_to_metadata(
    task_hit: dict[str, Any],
    fallback_filename: str = "CloudPrint.3mf",
) -> ThreeMFMetadata:
    """Convert a Bambu Cloud `/v1/user-service/my/tasks` hit into `ThreeMFMetadata`."""
    title = str(task_hit.get("title") or fallback_filename or "CloudPrint.3mf").strip()
    total_weight = float(task_hit.get("weight") or 0.0)
    ams_mapping = task_hit.get("amsDetailMapping") or []

    filaments: list[SliceFilamentUsage] = []
    unassigned_weight = 0.0

    if ams_mapping:
        logger.info(
            "Bambu Cloud task '%s' amsDetailMapping (%d entries): %s",
            title,
            len(ams_mapping),
            [
                {
                    k: e.get(k)
                    for k in ("ams", "amsId", "ams_id", "slotId", "slot_id", "target", "targetColor", "sourceColor", "weight")
                    if k in e
                }
                for e in ams_mapping[:12]
            ],
        )

    for idx, entry in enumerate(ams_mapping):
        weight = float(entry.get("weight") or 0.0)
        filament_id = str(entry.get("filamentId") or "").strip()
        color_raw = entry.get("targetColor") or entry.get("sourceColor") or entry.get("filamentColor")
        material = str(entry.get("filamentType") or "PLA").strip() or "PLA"

        # Extract physical (ams_id, slot_id) and global_tray_id from Bambu Cloud amsDetailMapping
        parsed_ams_id: Optional[int] = None
        parsed_slot_id: Optional[int] = None
        parsed_tray_id: Optional[int] = None

        raw_ams_id = entry.get("amsId") if entry.get("amsId") is not None else entry.get("ams_id")
        raw_slot_id = entry.get("slotId") if entry.get("slotId") is not None else entry.get("slot_id")

        if raw_ams_id is not None and raw_slot_id is not None:
            try:
                parsed_ams_id = int(raw_ams_id)
                parsed_slot_id = int(raw_slot_id)
                parsed_tray_id = (
                    parsed_ams_id
                    if parsed_ams_id in (254, 255) or parsed_ams_id >= 128
                    else (parsed_ams_id * 4) + parsed_slot_id
                )
            except (TypeError, ValueError):
                parsed_ams_id = None
                parsed_slot_id = None
                parsed_tray_id = None
        elif entry.get("ams") is not None:
            try:
                val = int(entry["ams"])
                if val >= 0:
                    parsed_tray_id = val
            except (TypeError, ValueError):
                parsed_tray_id = None

        if weight <= 0:
            if not filament_id and total_weight > 0 and len(ams_mapping) == 1:
                unassigned_weight += total_weight
            continue

        # Approximate length in mm assuming 1.75mm PLA-like density (1.24 g/cm^3) so density recalculation works
        approx_mm = round((weight / 1.24) * 1000.0 / (3.14159265 * (0.875 ** 2)), 2)
        filaments.append(
            SliceFilamentUsage(
                virtual_id=idx + 1,
                material=material,
                color_hex=normalize_hex_color(color_raw),
                used_grams=round(weight, 3),
                used_mm=approx_mm,
                tray_info_idx=filament_id,
                global_tray_id=parsed_tray_id,
                ams_id=parsed_ams_id,
                slot_id=parsed_slot_id,
            )
        )

    if not filaments and (unassigned_weight > 0 or total_weight > 0):
        w = round(unassigned_weight if unassigned_weight > 0 else total_weight, 3)
        approx_mm = round((w / 1.24) * 1000.0 / (3.14159265 * (0.875 ** 2)), 2)
        filaments.append(
            SliceFilamentUsage(
                virtual_id=1,
                material="PLA",
                color_hex="#64748B",
                used_grams=w,
                used_mm=approx_mm,
                tray_info_idx="",
            )
        )

    return ThreeMFMetadata(
        filename=title,
        filaments=filaments,
        total_grams=round(sum(f.used_grams for f in filaments), 3),
        total_mm=round(sum(f.used_mm for f in filaments), 2),
    )
