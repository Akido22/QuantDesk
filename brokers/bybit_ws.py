"""Bybit private websocket stream: order and execution events (SPEC FR-8).

Public interface is deliberately small: `start(on_order, on_execution)` spawns a
daemon thread, `stop()` asks it to exit. Message parsing and auth signing are
sync methods so they can be tested without a network.

Auth signature (documented v5): HMAC_SHA256(secret, "GET/realtime" + expires),
with `expires` = now_ms + 10_000.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

OrderCallback = Callable[[dict[str, Any]], None]
ExecutionCallback = Callable[[dict[str, Any]], None]

TESTNET_WS = "wss://stream-testnet.bybit.com/v5/private"
MAINNET_WS = "wss://stream.bybit.com/v5/private"


@dataclass(frozen=True, slots=True)
class BybitStreamCredentials:
    api_key: str
    api_secret: str
    testnet: bool = True


class BybitPrivateStream:
    def __init__(
        self,
        credentials: BybitStreamCredentials,
        *,
        url: str | None = None,
        ping_interval_seconds: float = 20.0,
    ) -> None:
        self._credentials = credentials
        self._url = url or (TESTNET_WS if credentials.testnet else MAINNET_WS)
        self._ping_interval = ping_interval_seconds
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._on_order: OrderCallback | None = None
        self._on_execution: ExecutionCallback | None = None

    # -- lifecycle ----------------------------------------------------------

    def start(self, on_order: OrderCallback, on_execution: ExecutionCallback) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._on_order = on_order
        self._on_execution = on_execution
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_thread, name="bybit-private-ws", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        self._on_order = None
        self._on_execution = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run_thread(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception:  # pragma: no cover - thread guard
            logger.exception("bybit websocket thread stopped")

    # -- testable pieces ----------------------------------------------------

    def auth_message(self, *, expires_ms: int | None = None) -> dict[str, Any]:
        expires = expires_ms if expires_ms is not None else int(time.time() * 1000) + 10_000
        signature = hmac.new(
            self._credentials.api_secret.encode("utf-8"),
            f"GET/realtime{expires}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return {
            "op": "auth",
            "args": [self._credentials.api_key, expires, signature],
        }

    @staticmethod
    def subscribe_message() -> dict[str, Any]:
        return {"op": "subscribe", "args": ["order", "execution"]}

    @staticmethod
    def ping_message() -> dict[str, Any]:
        return {"op": "ping"}

    def handle_message(self, payload: dict[str, Any]) -> None:
        topic = payload.get("topic")
        data = payload.get("data")
        if not isinstance(data, list):
            return
        if topic == "order" and self._on_order is not None:
            for item in data:
                if isinstance(item, dict):
                    self._on_order(item)
        elif topic == "execution" and self._on_execution is not None:
            for item in data:
                if isinstance(item, dict):
                    self._on_execution(item)

    # -- async loop ---------------------------------------------------------

    async def _run(self) -> None:  # pragma: no cover - requires network
        from websockets.asyncio.client import connect

        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with connect(self._url, ping_interval=None) as socket:
                    await socket.send(json.dumps(self.auth_message()))
                    await socket.send(json.dumps(self.subscribe_message()))
                    backoff = 1.0
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(socket.recv(), timeout=self._ping_interval)
                        except TimeoutError:
                            await socket.send(json.dumps(self.ping_message()))
                            continue
                        try:
                            payload = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        if isinstance(payload, dict):
                            self.handle_message(payload)
            except Exception:  # pragma: no cover - reconnect path
                logger.warning("bybit websocket reconnecting", exc_info=True)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)


__all__ = ["MAINNET_WS", "TESTNET_WS", "BybitPrivateStream", "BybitStreamCredentials"]
