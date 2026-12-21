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
        self._loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, practice_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._loop = asyncio.get_running_loop()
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
        """Fire-and-forget broadcast from sync code paths.

        The API's endpoints are plain functions, which FastAPI runs in worker
        threads with no event loop of their own, so the message is handed to
        the loop the screens are connected on.
        """
        if self._loop is None or self._loop.is_closed() or not self._clients.get(practice_id):
            return  # nobody is watching
        asyncio.run_coroutine_threadsafe(self.broadcast(practice_id, event), self._loop)


hub = QueueHub()
