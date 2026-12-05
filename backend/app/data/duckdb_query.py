"""DuckDB query engine over silver Parquet (read-only).

One connection per process, never shared without a lock (SPEC §9.8):
"один read-only коннект на процесс, не шаренный между потоками".
Every query lists its columns and filters by instrument/time, so Parquet
statistics and zone maps do the pruning.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import duckdb
import polars as pl

from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe

_BAR_COLUMNS = "ts, open, high, low, close, volume, is_closed, source, is_delayed, volume_unit"


@dataclass(frozen=True, slots=True)
class HistoryDepth:
    bars: int
    first_ts: datetime | None
    last_ts: datetime | None
    sources: int


class BarQueryEngine:
    def __init__(self, store: ParquetStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._connection: duckdb.DuckDBPyConnection | None = None

    # -- lifecycle ----------------------------------------------------------

    def _connect(self) -> duckdb.DuckDBPyConnection:
        if self._connection is None:
            # An in-memory database: DuckDB is a query engine here, not storage.
            self._connection = duckdb.connect(database=":memory:")
            self._connection.execute("SET threads = 2")
            # DuckDB renders TIMESTAMPTZ in the session timezone; the API must be UTC.
            self._connection.execute("SET TimeZone = 'UTC'")
        return self._connection

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def _query(self, sql: str, parameters: list[object]) -> pl.DataFrame:
        with self._lock:
            connection = self._connect()
            # `sql()` returns a relation and avoids the extra Arrow copy that a
            # DB-API result performs (DuckDB 2.x warning).
            table = connection.sql(sql, params=parameters).to_arrow_table()
        return _to_utc(cast(pl.DataFrame, pl.from_arrow(table)))

    @staticmethod
    def _glob(path: str) -> str:
        return path.replace("'", "''")

    # -- queries ------------------------------------------------------------

    def latest_bars(
        self, instrument_id: int, timeframe: Timeframe, limit: int = 500
    ) -> pl.DataFrame:
        glob = self._store.silver_glob(instrument_id, timeframe)
        if not self._store.has_silver(instrument_id, timeframe):
            return _empty_bars()
        sql = f"""
            SELECT {_BAR_COLUMNS}
            FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
            WHERE instrument_id = ?
            QUALIFY row_number() OVER (PARTITION BY ts ORDER BY ingested_at DESC) = 1
            ORDER BY ts DESC
            LIMIT ?
        """
        frame = self._query(sql, [instrument_id, limit])
        return frame.sort("ts")

    def depth(self, instrument_id: int, timeframe: Timeframe) -> HistoryDepth:
        glob = self._store.silver_glob(instrument_id, timeframe)
        if not self._store.has_silver(instrument_id, timeframe):
            return HistoryDepth(bars=0, first_ts=None, last_ts=None, sources=0)
        sql = f"""
            SELECT count(*) AS bars, min(ts) AS first_ts, max(ts) AS last_ts,
                   count(DISTINCT source) AS sources
            FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
            WHERE instrument_id = ?
        """
        row = self._query(sql, [instrument_id])
        bars = int(row.get_column("bars")[0])
        first_ts = _as_utc(row.get_column("first_ts")[0])
        last_ts = _as_utc(row.get_column("last_ts")[0])
        return HistoryDepth(
            bars=bars,
            first_ts=first_ts,
            last_ts=last_ts,
            sources=int(row.get_column("sources")[0]),
        )

    def recent_timestamps(
        self, instrument_id: int, timeframe: Timeframe, limit: int = 5000
    ) -> list[datetime]:
        glob = self._store.silver_glob(instrument_id, timeframe)
        if not self._store.has_silver(instrument_id, timeframe):
            return []
        sql = f"""
            SELECT ts
            FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
            WHERE instrument_id = ?
            ORDER BY ts DESC
            LIMIT ?
        """
        frame = self._query(sql, [instrument_id, limit])
        stamps = [
            value for value in frame.get_column("ts").to_list() if isinstance(value, datetime)
        ]
        # SQL orders newest-first for the LIMIT; gap counting needs ascending time.
        return sorted(stamps)

    def latest_bars_many(
        self,
        timeframe: Timeframe,
        limit: int = 500,
        instrument_ids: list[int] | None = None,
    ) -> pl.DataFrame:
        """Last `limit` bars per instrument — the §13 M1 latency benchmark query."""
        glob = self._store.silver_all_glob(timeframe)
        if not Path(self._store.silver_root).exists():
            return _empty_bars()
        instrument_filter = ""
        if instrument_ids is not None:
            placeholders = ",".join("?" * len(instrument_ids))
            instrument_filter = f"WHERE instrument_id IN ({placeholders})"
        sql = f"""
            WITH ranked AS (
                SELECT instrument_id, {_BAR_COLUMNS},
                       row_number() OVER (PARTITION BY instrument_id ORDER BY ts DESC) AS rn
                FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
                {instrument_filter}
            )
            SELECT instrument_id, {_BAR_COLUMNS}
            FROM ranked
            WHERE rn <= ?
            ORDER BY instrument_id, ts
        """
        parameters: list[object] = [*list(instrument_ids or []), limit]
        try:
            return self._query(sql, parameters)
        except duckdb.IOException:
            # No silver files for this timeframe yet.
            return _empty_bars()

    def depth_many(self, timeframe: Timeframe) -> pl.DataFrame:
        """Bars/first/last/sources for every instrument in one scan (list endpoint)."""
        glob = self._store.silver_all_glob(timeframe)
        if not Path(self._store.silver_root).exists():
            return pl.DataFrame(
                schema={
                    "instrument_id": pl.Int32,
                    "bars": pl.Int64,
                    "first_ts": pl.Datetime("us", "UTC"),
                    "last_ts": pl.Datetime("us", "UTC"),
                    "sources": pl.Int64,
                }
            )
        sql = f"""
            SELECT instrument_id, count(*) AS bars, min(ts) AS first_ts, max(ts) AS last_ts,
                   count(DISTINCT source) AS sources
            FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
            GROUP BY instrument_id
            ORDER BY instrument_id
        """
        try:
            return self._query(sql, [])
        except duckdb.IOException:  # pragma: no cover - guarded by the path check
            return pl.DataFrame()

    def latest_meta_many(self, timeframe: Timeframe) -> pl.DataFrame:
        """Provenance (source/delay/volume unit) of the newest bar per instrument."""
        glob = self._store.silver_all_glob(timeframe)
        if not Path(self._store.silver_root).exists():
            return pl.DataFrame(
                schema={
                    "instrument_id": pl.Int32,
                    "source": pl.Utf8,
                    "is_delayed": pl.Boolean,
                    "volume_unit": pl.Utf8,
                }
            )
        sql = f"""
            WITH ranked AS (
                SELECT instrument_id, source, is_delayed, volume_unit,
                       row_number() OVER (PARTITION BY instrument_id ORDER BY ts DESC) AS rn
                FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
            )
            SELECT instrument_id, source, is_delayed, volume_unit
            FROM ranked WHERE rn = 1
        """
        try:
            return self._query(sql, [])
        except duckdb.IOException:  # pragma: no cover - guarded by the path check
            return pl.DataFrame()

    def recent_timestamps_many(self, timeframe: Timeframe, limit: int = 600) -> pl.DataFrame:
        """Last `limit` timestamps per instrument, for the missing-bars metric.

        600 keeps the whole-universe scan inside the SPEC p95 REST budget while
        still covering ~25 days of hourly bars per instrument.
        """
        glob = self._store.silver_all_glob(timeframe)
        if not Path(self._store.silver_root).exists():
            return pl.DataFrame(schema={"instrument_id": pl.Int32, "ts": pl.Datetime("us", "UTC")})
        sql = f"""
            WITH ranked AS (
                SELECT instrument_id, ts,
                       row_number() OVER (PARTITION BY instrument_id ORDER BY ts DESC) AS rn
                FROM read_parquet('{self._glob(glob)}', hive_partitioning = false)
            )
            SELECT instrument_id, ts FROM ranked
            WHERE rn <= ?
            ORDER BY instrument_id, ts
        """
        try:
            return self._query(sql, [limit])
        except duckdb.IOException:  # pragma: no cover - guarded by the path check
            return pl.DataFrame()

    def storage_bytes(self) -> dict[str, int]:
        return self._store.storage_bytes()


def _to_utc(frame: pl.DataFrame) -> pl.DataFrame:
    """Force tz-aware columns back to UTC (defence in depth for SPEC FR-1)."""
    conversions = [
        pl.col(name).dt.convert_time_zone("UTC")
        for name, dtype in frame.schema.items()
        if isinstance(dtype, pl.Datetime) and dtype.time_zone not in (None, "UTC")
    ]
    return frame.with_columns(conversions) if conversions else frame


def _as_utc(value: object) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _empty_bars() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "ts": pl.Datetime("ms", "UTC"),
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "is_closed": pl.Boolean,
            "source": pl.Utf8,
            "is_delayed": pl.Boolean,
            "volume_unit": pl.Utf8,
        }
    )
