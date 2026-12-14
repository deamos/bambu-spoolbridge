import asyncio
import time

from backend.app.services.bambu_mqtt import BambuMqttManager, PrinterMqttWorker
from backend.app.services.ws_manager import WebSocketManager


class _HealthySocket:
    def __init__(self) -> None:
        self.accepted = False
        self.messages: list[str] = []
        self.closed = False

    async def accept(self) -> None:
        self.accepted = True

    async def send_text(self, message: str) -> None:
        self.messages.append(message)

    async def close(self) -> None:
        self.closed = True


class _StalledSocket(_HealthySocket):
    async def send_text(self, message: str) -> None:
        await asyncio.sleep(60)


def test_ws_broadcast_drops_stalled_client_without_blocking_healthy_client():
    async def _run():
        mgr = WebSocketManager()
        healthy = _HealthySocket()
        stalled = _StalledSocket()
        await mgr.connect(healthy)  # type: ignore[arg-type]
        await mgr.connect(stalled)  # type: ignore[arg-type]

        orig_send_one = mgr._send_one

        async def fast_send_one(ws, message, timeout=0.1):
            return await orig_send_one(ws, message, timeout=0.1)

        mgr._send_one = fast_send_one  # type: ignore[method-assign]

        t0 = time.monotonic()
        await mgr.broadcast("telemetry_update", {"printer_id": 1})
        elapsed = time.monotonic() - t0

        assert elapsed < 1.0
        assert len(healthy.messages) == 1
        assert stalled not in mgr._connections
        assert healthy in mgr._connections

    asyncio.run(_run())


def test_mqtt_worker_serializes_concurrent_payloads():
    async def _run():
        mgr = BambuMqttManager()
        mgr.set_loop(asyncio.get_running_loop())
        worker = PrinterMqttWorker(printer_id=1, manager=mgr)

        active = 0
        max_concurrent = 0
        processed: list[int] = []
        done = asyncio.Event()

        async def fake_handle(payload: dict):
            nonlocal active, max_concurrent
            active += 1
            max_concurrent = max(max_concurrent, active)
            await asyncio.sleep(0.02)
            processed.append(payload["seq"])
            active -= 1
            if len(processed) == 5:
                done.set()

        worker._handle_print_payload = fake_handle  # type: ignore[method-assign]

        for i in range(5):
            worker._enqueue_print_payload({"seq": i})

        await asyncio.wait_for(done.wait(), timeout=2.0)
        assert max_concurrent == 1
        assert processed == [0, 1, 2, 3, 4]

    asyncio.run(_run())
