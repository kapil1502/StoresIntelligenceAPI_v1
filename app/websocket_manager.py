from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import WebSocket

logger = logging.getLogger("store_intelligence")


class ConnectionManager:
    """Manages active WebSocket connections and broadcasts events to clients."""

    def __init__(self):
        self.active_connections: dict[str, list[WebSocket]] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop

    async def connect(self, websocket: WebSocket, store_id: str = "__all__"):
        await websocket.accept()
        if store_id not in self.active_connections:
            self.active_connections[store_id] = []
        self.active_connections[store_id].append(websocket)

    def disconnect(self, websocket: WebSocket, store_id: str = "__all__"):
        conns = self.active_connections.get(store_id, [])
        if websocket in conns:
            conns.remove(websocket)

    async def broadcast(self, store_id: str, message: dict):
        text = json.dumps(message, default=str)
        targets = self.active_connections.get(store_id, [])
        disconnected = []
        for ws in targets:
            try:
                await ws.send_text(text)
            except Exception:
                disconnected.append(ws)
        for ws in disconnected:
            self.disconnect(ws, store_id)

    def broadcast_sync(self, store_id: str, message: dict):
        """Fire-and-forget broadcast from a synchronous context (threadpool)."""
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(
            self.broadcast(store_id, message), self._loop
        )


manager = ConnectionManager()
