"""Live queue updates over WebSockets.

This in-memory hub works for a single server process. When running more than
one API instance, replace it with Redis pub/sub so every instance hears every
update.
"""

import asyncio
from collections import defaultdict

from fastapi import WebSocket


class QueueHub:
    def __init__(self) -> None:
        self._clients: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, practice_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._clients[practice_id].add(ws)

    def disconnect(self, practice_id: str, ws: WebSocket) -> None:
        self._clients[practice_id].discard(ws)

    async def broadcast(self, practice_id: str, event: dict) -> None:
        dead = []
        for ws in list(self._clients[practice_id]):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(practice_id, ws)

    def notify(self, practice_id: str, event: dict) -> None:
        """Fire-and-forget broadcast from sync code paths."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(self.broadcast(practice_id, event))


hub = QueueHub()
