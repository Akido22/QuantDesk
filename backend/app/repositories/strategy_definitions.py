"""SQL for user-defined strategies; all access goes through this repository."""

from __future__ import annotations

import json
from typing import cast

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.models.market import Timeframe
from app.models.strategy_definitions import StrategyDefinitionRecord
from app.repositories.base import BaseRepository


class StrategyDefinitionRepository(BaseRepository):
    def list_all(self) -> list[StrategyDefinitionRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT id, name, instrument_id, provider, timeframe, mode,"
                    " min_matches, require_no_conflict, direction, rules, status,"
                    " created_at, updated_at FROM strategy_definitions ORDER BY id"
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]

    def get(self, definition_id: int) -> StrategyDefinitionRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    "SELECT id, name, instrument_id, provider, timeframe, mode,"
                    " min_matches, require_no_conflict, direction, rules, status,"
                    " created_at, updated_at FROM strategy_definitions WHERE id = ?",
                    (definition_id,),
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def create(
        self,
        *,
        name: str,
        instrument_id: int,
        provider: str | None,
        timeframe: Timeframe,
        mode: str,
        min_matches: int,
        require_no_conflict: bool,
        direction: str,
        rules: list[dict[str, object]],
        created_by: int | None,
    ) -> StrategyDefinitionRecord:
        now = utc_now_iso()
        with self.engine.begin() as connection:
            result = connection.exec_driver_sql(
                "INSERT INTO strategy_definitions"
                " (name, instrument_id, provider, timeframe, mode, min_matches,"
                "  require_no_conflict, direction, rules, status,"
                " created_by, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?)",
                (
                    name,
                    instrument_id,
                    provider,
                    timeframe.value,
                    mode,
                    min_matches,
                    int(require_no_conflict),
                    direction,
                    json.dumps(rules, separators=(",", ":")),
                    created_by,
                    now,
                    now,
                ),
            )
            new_id = int(result.lastrowid or 0)
        record = self.get(new_id)
        if record is None:  # pragma: no cover - just inserted
            raise RuntimeError("strategy definition vanished after insert")
        return record

    def update(
        self,
        definition_id: int,
        *,
        name: str,
        instrument_id: int,
        provider: str | None,
        timeframe: Timeframe,
        mode: str,
        min_matches: int,
        require_no_conflict: bool,
        direction: str,
        rules: list[dict[str, object]],
        status: str,
    ) -> StrategyDefinitionRecord | None:
        with self.engine.begin() as connection:
            result = connection.exec_driver_sql(
                "UPDATE strategy_definitions SET name = ?, instrument_id = ?, provider = ?,"
                " timeframe = ?, mode = ?, min_matches = ?, require_no_conflict = ?,"
                " direction = ?, rules = ?, status = ?, updated_at = ? WHERE id = ?",
                (
                    name,
                    instrument_id,
                    provider,
                    timeframe.value,
                    mode,
                    min_matches,
                    int(require_no_conflict),
                    direction,
                    json.dumps(rules, separators=(",", ":")),
                    status,
                    utc_now_iso(),
                    definition_id,
                ),
            )
            if result.rowcount == 0:
                return None
        return self.get(definition_id)

    def delete(self, definition_id: int) -> bool:
        with self.engine.begin() as connection:
            result = connection.exec_driver_sql(
                "DELETE FROM strategy_definitions WHERE id = ?", (definition_id,)
            )
            return result.rowcount > 0


def _to_record(row: RowMapping) -> StrategyDefinitionRecord:
    raw = row["rules"]
    parsed: list[dict[str, object]] = []
    if isinstance(raw, str):
        loaded = json.loads(raw)
        if isinstance(loaded, list):
            parsed = [cast(dict[str, object], item) for item in loaded if isinstance(item, dict)]
    return StrategyDefinitionRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        instrument_id=int(row["instrument_id"]),
        provider=None if row["provider"] is None else str(row["provider"]),
        timeframe=Timeframe(str(row["timeframe"])),
        mode=str(row["mode"]),
        min_matches=int(row["min_matches"]),
        require_no_conflict=bool(row["require_no_conflict"]),
        direction=str(row["direction"]),
        rules=tuple(parsed),
        status=str(row["status"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


__all__ = ["StrategyDefinitionRepository"]
