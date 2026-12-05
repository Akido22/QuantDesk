"""Ingest runs: one row per history download attempt (SPEC §10)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.engine import RowMapping

from app.core.clock import utc_now_iso
from app.repositories.base import BaseRepository

_COLUMNS = (
    "id, instrument_id, provider, timeframe, from_ts, to_ts, status, rows_written,"
    " started_at, finished_at"
)


@dataclass(frozen=True, slots=True)
class IngestRunRecord:
    id: int
    instrument_id: int | None
    provider: str
    timeframe: str
    from_ts: str | None
    to_ts: str | None
    status: str
    rows_written: int
    started_at: str | None
    finished_at: str | None


class IngestRunRepository(BaseRepository):
    def start(
        self,
        *,
        instrument_id: int,
        provider: str,
        timeframe: str,
        from_ts: str,
        to_ts: str,
    ) -> int:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO ingest_runs"
                " (instrument_id, provider, timeframe, from_ts, to_ts, status,"
                "  rows_written, started_at)"
                " VALUES (?, ?, ?, ?, ?, 'running', 0, ?)",
                (instrument_id, provider, timeframe, from_ts, to_ts, utc_now_iso()),
            )
            run_id = int(connection.exec_driver_sql("SELECT last_insert_rowid()").scalar_one())
        return run_id

    def finish(self, run_id: int, *, status: str, rows_written: int) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE ingest_runs SET status = ?, rows_written = ?, finished_at = ? WHERE id = ?",
                (status, rows_written, utc_now_iso(), run_id),
            )

    def latest(self, instrument_id: int, timeframe: str) -> IngestRunRecord | None:
        with self.engine.connect() as connection:
            row = (
                connection.exec_driver_sql(
                    f"SELECT {_COLUMNS} FROM ingest_runs"
                    " WHERE instrument_id = ? AND timeframe = ?"
                    " ORDER BY id DESC LIMIT 1",
                    (instrument_id, timeframe),
                )
                .mappings()
                .one_or_none()
            )
        return _to_record(row) if row is not None else None

    def latest_many(self, timeframe: str) -> dict[int, IngestRunRecord]:
        """Newest run per instrument for one timeframe — one query for the list view."""
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    "SELECT id, instrument_id, provider, timeframe, from_ts, to_ts, status,"
                    " rows_written, started_at, finished_at FROM ("
                    "  SELECT *, row_number() OVER ("
                    "    PARTITION BY instrument_id ORDER BY id DESC) AS rn"
                    "  FROM ingest_runs WHERE timeframe = ?"
                    ") WHERE rn = 1",
                    (timeframe,),
                )
                .mappings()
                .all()
            )
        result: dict[int, IngestRunRecord] = {}
        for row in rows:
            record = _to_record(row)
            if record.instrument_id is not None:
                result[record.instrument_id] = record
        return result

    def recent(self, limit: int = 20) -> list[IngestRunRecord]:
        with self.engine.connect() as connection:
            rows = (
                connection.exec_driver_sql(
                    f"SELECT {_COLUMNS} FROM ingest_runs ORDER BY id DESC LIMIT ?",
                    (limit,),
                )
                .mappings()
                .all()
            )
        return [_to_record(row) for row in rows]


def _to_record(row: RowMapping) -> IngestRunRecord:
    instrument_id = row["instrument_id"]
    return IngestRunRecord(
        id=int(row["id"]),
        instrument_id=int(instrument_id) if instrument_id is not None else None,
        provider=str(row["provider"]),
        timeframe=str(row["timeframe"]),
        from_ts=None if row["from_ts"] is None else str(row["from_ts"]),
        to_ts=None if row["to_ts"] is None else str(row["to_ts"]),
        status=str(row["status"]),
        rows_written=int(row["rows_written"]),
        started_at=None if row["started_at"] is None else str(row["started_at"]),
        finished_at=None if row["finished_at"] is None else str(row["finished_at"]),
    )
