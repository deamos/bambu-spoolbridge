import base64
import json
import os
import tempfile
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.app.services.bambu_cloud import (
    BambuCloudClient,
    extract_uid_from_jwt,
    get_cloud_api_base,
    get_cloud_mqtt_host,
    parse_cloud_task_to_metadata,
)


def _make_fake_jwt(payload: dict) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256"}).encode()).decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{header}.{body}.sig"


def test_extract_uid_from_jwt_and_regions():
    jwt_with_u = _make_fake_jwt({"username": "u_987654321"})
    assert extract_uid_from_jwt(jwt_with_u) == "987654321"

    jwt_with_uid = _make_fake_jwt({"uid": 123456})
    assert extract_uid_from_jwt(jwt_with_uid) == "123456"

    assert extract_uid_from_jwt("not-a-jwt") == ""
    assert get_cloud_api_base("global") == "https://api.bambulab.com"
    assert get_cloud_mqtt_host("global") == "us.mqtt.bambulab.com"
    assert get_cloud_api_base("cn") == "https://api.bambulab.cn"
    assert get_cloud_mqtt_host("cn") == "cn.mqtt.bambulab.com"


def test_parse_cloud_task_to_metadata():
    task_hit = {
        "id": 4242,
        "title": "Multicolor Benchy",
        "weight": 28.5,
        "amsDetailMapping": [
            {
                "ams": 0,
                "filamentId": "GFA00",
                "filamentType": "PLA",
                "targetColor": "F97316FF",
                "weight": 18.0,
            },
            {
                "ams": 1,
                "filamentId": "GFA01",
                "filamentType": "PETG",
                "sourceColor": "2563EBFF",
                "weight": 10.5,
            },
        ],
    }
    meta = parse_cloud_task_to_metadata(task_hit)
    assert meta.filename == "Multicolor Benchy"
    assert len(meta.filaments) == 2
    assert meta.total_grams == 28.5
    assert meta.filaments[0].material == "PLA"
    assert meta.filaments[0].color_hex == "#F97316"
    assert meta.filaments[0].used_grams == 18.0
    assert meta.filaments[1].material == "PETG"
    assert meta.filaments[1].color_hex == "#2563EB"
    assert meta.filaments[1].used_grams == 10.5


def test_parse_cloud_task_external_spool_fallback():
    task_hit = {
        "id": 999,
        "title": "External TPU Bracket",
        "weight": 42.2,
        "amsDetailMapping": [{"filamentId": "", "weight": 0}],
    }
    meta = parse_cloud_task_to_metadata(task_hit)
    assert len(meta.filaments) == 1
    assert meta.filaments[0].used_grams == 42.2
    assert meta.total_grams == 42.2


def test_bambu_cloud_api_login_verify_discover_and_import():
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="spoolbridge_cloud_test_")
    from backend.app.main import app

    fake_token = _make_fake_jwt({"username": "u_555123"})
    fake_devices = [
        {
            "serial_number": "01P00A99990001",
            "name": "P1S Cloud Studio",
            "model": "Bambu Lab P1S",
            "access_code": "12345678",
            "online": True,
            "print_status": "IDLE",
        }
    ]

    with TestClient(app) as client:
        # Ensure clean slate for test serials
        for p in client.get("/api/printers").json():
            if p["serial_number"] in ("01P00A99990001", "03919A00000002"):
                client.delete(f"/api/printers/{p['id']}")
        client.post("/api/bambu-cloud/logout")

        # Initially not signed in
        st = client.get("/api/bambu-cloud/status")
        assert st.status_code == 200
        assert st.json()["connected"] is False

        # Step 1: Login requests email verification code
        with patch.object(
            BambuCloudClient,
            "login",
            new=AsyncMock(
                return_value={
                    "status": "needs_verification_code",
                    "detail": "Verification code sent",
                }
            ),
        ):
            res = client.post(
                "/api/bambu-cloud/login",
                json={"email": "maker@example.com", "password": "secret", "region": "global"},
            )
            assert res.status_code == 200
            assert res.json()["status"] == "needs_verification_code"

        # Step 2: Verify code completes sign-in
        with patch.object(
            BambuCloudClient,
            "verify_code",
            new=AsyncMock(
                return_value={
                    "status": "success",
                    "access_token": fake_token,
                    "uid": "555123",
                    "detail": "Signed in",
                }
            ),
        ):
            res = client.post(
                "/api/bambu-cloud/verify",
                json={"email": "maker@example.com", "code": "654321", "region": "global"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["status"] == "success"
            assert body["account"]["connected"] is True
            assert body["account"]["uid"] == "555123"
            assert body["account"]["email"] == "maker@example.com"

        # Step 3: Discover bound devices and import one
        with patch.object(
            BambuCloudClient,
            "get_bound_devices",
            new=AsyncMock(return_value=fake_devices),
        ):
            devs = client.get("/api/bambu-cloud/devices")
            assert devs.status_code == 200
            assert len(devs.json()) == 1
            assert devs.json()[0]["already_added"] is False

            with patch("backend.app.routers.bambu_cloud.mqtt_manager.start_printer"):
                imp = client.post(
                    "/api/bambu-cloud/import",
                    json={"serial_numbers": ["01P00A99990001"]},
                )
                assert imp.status_code == 200
                imported = imp.json()
                assert len(imported) == 1
                assert imported[0]["connection_mode"] == "cloud"
                assert imported[0]["serial_number"] == "01P00A99990001"

            # Now already_added should be True
            devs_after = client.get("/api/bambu-cloud/devices")
            assert devs_after.status_code == 200
            assert devs_after.json()[0]["already_added"] is True

        # Step 4: Manual cloud printer creation works without IP or access code, while LAN requires them
        bad_lan = client.post(
            "/api/printers",
            json={
                "name": "Bad LAN",
                "model": "Bambu Lab A1",
                "connection_mode": "lan",
                "serial_number": "03919A00000001",
            },
        )
        assert bad_lan.status_code == 422

        with patch("backend.app.routers.printers.mqtt_manager.start_printer"):
            good_cloud = client.post(
                "/api/printers",
                json={
                    "name": "Manual Cloud A1",
                    "model": "Bambu Lab A1",
                    "connection_mode": "cloud",
                    "serial_number": "03919A00000002",
                },
            )
            assert good_cloud.status_code == 201
            assert good_cloud.json()["connection_mode"] == "cloud"
            assert good_cloud.json()["ip_address"] == ""

        # Step 5: Logout clears credentials and clean up test printers
        out = client.post("/api/bambu-cloud/logout")
        assert out.status_code == 200
        assert out.json()["connected"] is False
        for p in client.get("/api/printers").json():
            if p["serial_number"] in ("01P00A99990001", "03919A00000002"):
                client.delete(f"/api/printers/{p['id']}")


def test_bambu_cloud_connected_when_uid_initially_missing_and_manual_uid():
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="spoolbridge_cloud_uid_test_")
    from backend.app.main import app

    with TestClient(app) as client:
        with patch.object(
            BambuCloudClient,
            "login",
            new=AsyncMock(
                return_value={
                    "status": "success",
                    "access_token": "opaque_non_jwt_token",
                    "uid": "",
                    "detail": "Signed in",
                }
            ),
        ):
            res = client.post(
                "/api/bambu-cloud/login",
                json={"email": "maker@example.com", "password": "secret", "region": "global"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["status"] == "success"
            assert body["account"]["connected"] is True
            assert body["account"]["uid"] == ""

        # Updating UID normalizes u_ prefix
        with patch("backend.app.routers.bambu_cloud.mqtt_manager.restart_cloud_printers"):
            upd = client.patch("/api/bambu-cloud/uid", json={"uid": "u_777888999"})
            assert upd.status_code == 200
            assert upd.json()["connected"] is True
            assert upd.json()["uid"] == "777888999"
