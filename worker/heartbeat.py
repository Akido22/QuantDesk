"""Worker heartbeat: the row in `locks` that `/readyz` and the UI read.

A heartbeat is simpler and more truthful than "is the process alive": a dead
worker stops refreshing the row, and readiness flips to `degraded` after the TTL.
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

from app.repositories.locks import WORKER_HEARTBEAT_LOCK, LockRepository

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_SECONDS = 10.0


class HeartbeatSender:
    def __init__(
        self,
        locks: LockRepository,
        *,
        owner: str,
        ttl_seconds: int,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
    ) -> None:
        self._locks = locks
        self._owner = owner
        self._ttl = timedelta(seconds=ttl_seconds)
        self._interval = interval_seconds

    def beat(self) -> bool:
        """Refresh the heartbeat. False means a live foreign owner holds the lock."""
        try:
            return self._locks.acquire(WORKER_HEARTBEAT_LOCK, self._owner, self._ttl)
        except Exception:
            logger.exception("worker heartbeat failed")
            return False

    def run_forever(self, stop_event: threading.Event) -> None:
        self.beat()
        while not stop_event.wait(self._interval):
            self.beat()

    def release(self) -> None:
        try:
            self._locks.release(WORKER_HEARTBEAT_LOCK, self._owner)
        except Exception:
            logger.exception("worker heartbeat release failed")
