"""Provider registry rows (SPEC §10 `providers`)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import RowMapping

from app.repositories.base import BaseRepository


@dataclass(frozen=True, slots=True)
class ProviderRecord:
    id: str
    kind: str
    enabled: bool
    weight_default: int


class ProviderRepository(BaseRepository):
    def list_all(self) -> list[ProviderRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT id, kind, enabled, weight_default FROM providers ORDER BY id"
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]


def _to_record(row: RowMapping) -> ProviderRecord:
    return ProviderRecord(
        id=str(row["id"]),
        kind=str(row["kind"]),
        enabled=bool(row["enabled"]),
        weight_default=int(row["weight_default"]),
    )
