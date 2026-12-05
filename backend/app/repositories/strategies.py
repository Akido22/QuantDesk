"""Strategy registry rows (SPEC §10 `strategies`, FR-4)."""

from __future__ import annotations

import json
from typing import Any, cast

from sqlalchemy.engine import RowMapping

from app.models.signals import StrategyRecord
from app.repositories.base import BaseRepository


class StrategyRepository(BaseRepository):
    def list_active(self) -> list[StrategyRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT id, name, code_ref, params, mode, status"
                    " FROM strategies WHERE status = 'active' ORDER BY id"
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]

    def get_by_key(self, key: str) -> StrategyRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    "SELECT id, name, code_ref, params, mode, status"
                    " FROM strategies WHERE code_ref = ?",
                    (key,),
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None


def _to_record(row: RowMapping) -> StrategyRecord:
    raw_params = row["params"]
    params: dict[str, Any] = {}
    if isinstance(raw_params, str) and raw_params:
        try:
            parsed = json.loads(raw_params)
        except json.JSONDecodeError:
            parsed = {}
        if isinstance(parsed, dict):
            params = cast(dict[str, Any], parsed)
    return StrategyRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        key=str(row["code_ref"]),
        params=params,
        mode=str(row["mode"]),
        status=str(row["status"]),
    )
