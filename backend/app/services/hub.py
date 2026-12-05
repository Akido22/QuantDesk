"""WebSocket hub: fan-out of status snapshots to every connected browser."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import WebSocket
from starlette.concurrency import run_in_threadpool

from app.core.clock import to_iso, utc_now
from app.services.status import StatusReport, StatusService

logger = logging.getLogger(__name__)


class ConnectionManager:
    """Tracks live WS clients; a failed send drops the client instead of raising."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def register(self, websocket: WebSocket) -> None:
        """Track a socket that has already been accepted and authenticated."""
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def broadcast(self, message: dict[str, Any]) -> None:
        if not self._connections:
            return
        async with self._lock:
            targets = list(self._connections)
        results = await asyncio.gather(
            *(socket.send_json(message) for socket in targets), return_exceptions=True
        )
        for socket, result in zip(targets, results, strict=True):
            if isinstance(result, BaseException):
                logger.debug("dropping ws client after send failure")
                await self.disconnect(socket)


def status_message(report: StatusReport) -> dict[str, Any]:
    return {
        "type": "status",
        "ts": to_iso(utc_now()),
        "data": report.model_dump(mode="json"),
    }


async def status_broadcaster(
    manager: ConnectionManager,
    service: StatusService,
    *,
    interval_seconds: float,
    stop_event: asyncio.Event,
) -> None:
    """Push a status snapshot every `interval_seconds` until `stop_event` is set.

    `StatusService.build()` is synchronous SQLite work, so it runs in the thread
    pool: the event loop must never block on the database (SPEC §8).
    """
    while not stop_event.is_set():
        try:
            report = await run_in_threadpool(service.build)
            await manager.broadcast(status_message(report))
        except Exception:
            logger.exception("status broadcast failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
