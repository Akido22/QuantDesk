"""Audit log: every action that changes state with money at stake (SPEC §7, FR-9)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.repositories.base import BaseRepository


@dataclass(frozen=True, slots=True)
class AuditRecord:
    id: int
    actor: str
    action: str
    entity: str | None
    entity_id: str | None
    payload: str | None
    ts: str


class AuditRepository(BaseRepository):
    def record(
        self,
        *,
        actor: str,
        action: str,
        entity: str | None = None,
        entity_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO audit_log (actor, action, entity, entity_id, payload, ts)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    actor,
                    action,
                    entity,
                    entity_id,
                    json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                    utc_now_iso(),
                ),
            )

    def recent(self, limit: int = 50) -> list[AuditRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT id, actor, action, entity, entity_id, payload, ts"
                    " FROM audit_log ORDER BY id DESC LIMIT ?",
                    (limit,),
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]


def _to_record(row: RowMapping) -> AuditRecord:
    return AuditRecord(
        id=int(row["id"]),
        actor=str(row["actor"]),
        action=str(row["action"]),
        entity=None if row["entity"] is None else str(row["entity"]),
        entity_id=None if row["entity_id"] is None else str(row["entity_id"]),
        payload=None if row["payload"] is None else str(row["payload"]),
        ts=str(row["ts"]),
    )
