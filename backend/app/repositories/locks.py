"""Process locks / heartbeats: `locks(name TEXT PK, owner, expires_at)`.

Used in M0 for the worker heartbeat that `/readyz` reads, and in M5+ for
"one engine per account" (FR-8).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.engine import RowMapping

from app.core.clock import parse_iso, to_iso, utc_now
from app.repositories.base import BaseRepository

WORKER_HEARTBEAT_LOCK = "worker:heartbeat"


@dataclass(frozen=True, slots=True)
class LockRecord:
    name: str
    owner: str
    expires_at: datetime


class LockRepository(BaseRepository):
    def acquire(self, name: str, owner: str, ttl: timedelta) -> bool:
        """Insert or refresh a lock; returns False when a live foreign owner holds it."""
        now = utc_now()
        expires_at = to_iso(now + ttl)
        with self.engine.begin() as connection:
            cursor = connection.exec_driver_sql(
                "INSERT INTO locks (name, owner, expires_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO UPDATE SET owner = excluded.owner,"
                " expires_at = excluded.expires_at"
                " WHERE locks.owner = excluded.owner OR locks.expires_at <= ?",
                (name, owner, expires_at, to_iso(now)),
            )
            return cursor.rowcount > 0

    def get(self, name: str) -> LockRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    "SELECT name, owner, expires_at FROM locks WHERE name = ?", (name,)
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def release(self, name: str, owner: str) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "DELETE FROM locks WHERE name = ? AND owner = ?", (name, owner)
            )


def _to_record(row: RowMapping) -> LockRecord:
    return LockRecord(
        name=str(row["name"]),
        owner=str(row["owner"]),
        expires_at=parse_iso(str(row["expires_at"])),
    )
