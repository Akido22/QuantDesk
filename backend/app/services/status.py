"""System status: what `/readyz`, `/api/v1/status` and the WS channel report.

Everything here is read-only and cheap: SQLite `SELECT 1`, the applied migration
set, and the worker heartbeat row in `locks` (SPEC §7, §8).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.clock import utc_now
from app.core.config import Settings
from app.data.migrations import discover_migrations
from app.repositories.locks import WORKER_HEARTBEAT_LOCK, LockRepository

logger = logging.getLogger(__name__)

ComponentState = Literal["ok", "degraded", "down"]
OverallState = Literal["ok", "degraded", "down"]


class ComponentStatus(BaseModel):
    name: str
    status: ComponentState
    detail: str | None = None


class StatusReport(BaseModel):
    status: OverallState
    version: str
    env: str
    ready: bool
    trading_mode: Literal["paper", "live"] = "paper"
    live_trading_enabled: bool = False
    server_time: datetime
    uptime_seconds: float = Field(ge=0)
    schema_version: str | None = None
    pending_migrations: int = Field(ge=0)
    components: list[ComponentStatus]


class StatusService:
    def __init__(
        self,
        *,
        settings: Settings,
        locks: LockRepository,
        started_at: datetime,
    ) -> None:
        self._settings = settings
        self._locks = locks
        self._started_at = started_at
        self._migration_versions = [m.version for m in discover_migrations()]

    def build(self) -> StatusReport:
        components = [self._database_component(), self._worker_component()]
        overall: OverallState = "ok"
        if any(component.status == "down" for component in components):
            overall = "down"
        elif any(component.status == "degraded" for component in components):
            overall = "degraded"

        db_component = components[0]
        schema_version = self._schema_version()
        pending = self._pending_count()
        return StatusReport(
            status=overall,
            version=self._settings.version,
            env=self._settings.env,
            ready=db_component.status != "down" and pending == 0,
            server_time=utc_now(),
            uptime_seconds=max(0.0, (utc_now() - self._started_at).total_seconds()),
            schema_version=schema_version,
            pending_migrations=pending,
            components=components,
        )

    # -- components ---------------------------------------------------------

    def _database_component(self) -> ComponentStatus:
        try:
            with self._locks.engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1").scalar_one()
        except Exception as exc:
            logger.warning("database probe failed", extra={"error": type(exc).__name__})
            return ComponentStatus(name="database", status="down", detail=type(exc).__name__)
        return ComponentStatus(
            name="database",
            status="ok",
            detail=f"sqlite {self._settings.database_path.name}",
        )

    def _worker_component(self) -> ComponentStatus:
        ttl = self._settings.worker_heartbeat_ttl_seconds
        try:
            record = self._locks.get(WORKER_HEARTBEAT_LOCK)
        except Exception as exc:
            logger.warning("worker heartbeat probe failed", extra={"error": type(exc).__name__})
            return ComponentStatus(name="worker", status="degraded", detail="heartbeat unreadable")

        now = utc_now()
        if record is None:
            return ComponentStatus(
                name="worker", status="degraded", detail="no heartbeat yet (worker not started)"
            )
        seconds_since_beat = ttl - (record.expires_at - now).total_seconds()
        if record.expires_at <= now:
            stale_for = int(now.timestamp() - record.expires_at.timestamp())
            return ComponentStatus(
                name="worker",
                status="degraded",
                detail=f"heartbeat stale by {stale_for}s",
            )
        return ComponentStatus(
            name="worker",
            status="ok",
            detail=f"beat {max(0, int(seconds_since_beat))}s ago, pid {record.owner}",
        )

    def _schema_version(self) -> str | None:
        try:
            with self._locks.engine.connect() as connection:
                value = connection.exec_driver_sql(
                    "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
                ).scalar_one_or_none()
        except Exception:
            return None
        return str(value) if value is not None else None

    def _pending_count(self) -> int:
        try:
            with self._locks.engine.connect() as connection:
                applied = {
                    str(row[0])
                    for row in connection.exec_driver_sql(
                        "SELECT version FROM schema_migrations"
                    ).all()
                }
        except Exception:
            return len(self._migration_versions)
        return len([version for version in self._migration_versions if version not in applied])
