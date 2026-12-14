import asyncio
import json
import logging
from typing import Any, Optional

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class WebSocketManager:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def _send_one(self, ws: WebSocket, message: str, timeout: float = 3.0) -> Optional[WebSocket]:
        try:
            await asyncio.wait_for(ws.send_text(message), timeout=timeout)
            return None
        except Exception:
            try:
                await asyncio.wait_for(ws.close(), timeout=1.0)
            except Exception:
                pass
            return ws

    async def broadcast(self, event_type: str, data: Any = None) -> None:
        message = json.dumps({"type": event_type, "data": data or {}}, default=str)
        async with self._lock:
            targets = list(self._connections)
        if not targets:
            return
        results = await asyncio.gather(*(self._send_one(ws, message) for ws in targets))
        dead = [ws for ws in results if ws is not None]
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)


ws_manager = WebSocketManager()
