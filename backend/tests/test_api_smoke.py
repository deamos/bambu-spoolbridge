import os
import tempfile

from fastapi.testclient import TestClient


def test_api_health_demo_seed_and_kpis():
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="spoolbridge_test_")
    from backend.app.main import app

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        demo = client.post("/api/printers/demo/seed")
        assert demo.status_code == 200
        printer = demo.json()
        units = printer["ams_units"]
        total_slots = sum(len(u["slots"]) for u in units)
        assert len(units) == 4
        assert total_slots == 10

        printers = client.get("/api/printers")
        assert printers.status_code == 200
        assert len(printers.json()) >= 1

        kpis = client.get("/api/history/kpis")
        assert kpis.status_code == 200
        assert "total_grams_30d" in kpis.json()
