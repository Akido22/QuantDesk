"""Parquet storage: bronze ("as received") and silver (canonical series).

Layout from SPEC §9.7:

    data/bronze/provider=<p>/instrument_id=<id>/timeframe=<tf>/year=<Y>/month=<M>/part-<uuid>.parquet
    data/silver/instrument_id=<id>/timeframe=<tf>/year=<Y>/month=<M>/part-0.parquet

Rules enforced here (ADR-002):
* bronze is immutable: every ingest writes a new `part-<uuid>.parquet`, files are
  never appended to or overwritten; duplicates are removed on read;
* every write is atomic: temp file in the same directory, then `os.replace`;
* silver is rebuilt from bronze deterministically and a partition is replaced
  atomically (stable file name), never appended to;
* `source` and `filled_from_fallback` keep provenance inside silver.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from app.models.market import Bar, SourceSpec, Timeframe

BRONZE_SCHEMA = pa.schema(
    [
        ("instrument_id", pa.int32()),
        ("ts", pa.timestamp("ms", tz="UTC")),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.float64()),
        ("is_closed", pa.bool_()),
        ("provider_symbol", pa.string()),
        ("source", pa.string()),
        ("is_delayed", pa.bool_()),
        ("volume_unit", pa.string()),
        ("ingested_at", pa.timestamp("ms", tz="UTC")),
    ]
)

SILVER_SCHEMA = pa.schema(
    [
        ("instrument_id", pa.int32()),
        ("ts", pa.timestamp("ms", tz="UTC")),
        ("open", pa.float64()),
        ("high", pa.float64()),
        ("low", pa.float64()),
        ("close", pa.float64()),
        ("volume", pa.float64()),
        ("is_closed", pa.bool_()),
        ("source", pa.string()),
        ("filled_from_fallback", pa.bool_()),
        ("is_delayed", pa.bool_()),
        ("volume_unit", pa.string()),
        ("ingested_at", pa.timestamp("ms", tz="UTC")),
    ]
)

SILVER_COLUMNS = [field.name for field in SILVER_SCHEMA]

#: A close deviation above this share of the price is reported as a conflict.
CONFLICT_THRESHOLD = 0.005


@dataclass(frozen=True, slots=True)
class SilverBuild:
    instrument_id: int
    timeframe: Timeframe
    rows: int
    partitions: tuple[str, ...]
    sources_used: tuple[str, ...]
    fallback_rows: int
    conflicts: int
    max_conflict_pct: float


class ParquetStore:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._bronze_root = data_dir / "bronze"
        self._silver_root = data_dir / "silver"

    # -- paths --------------------------------------------------------------

    @property
    def bronze_root(self) -> Path:
        return self._bronze_root

    @property
    def silver_root(self) -> Path:
        return self._silver_root

    def bronze_partition_dir(
        self, provider: str, instrument_id: int, timeframe: Timeframe, moment: datetime
    ) -> Path:
        return (
            self._bronze_root
            / f"provider={provider}"
            / f"instrument_id={instrument_id}"
            / f"timeframe={timeframe.value}"
            / f"year={moment.year:04d}"
            / f"month={moment.month:02d}"
        )

    def silver_partition_dir(
        self, instrument_id: int, timeframe: Timeframe, moment: datetime
    ) -> Path:
        return (
            self._silver_root
            / f"instrument_id={instrument_id}"
            / f"timeframe={timeframe.value}"
            / f"year={moment.year:04d}"
            / f"month={moment.month:02d}"
        )

    def silver_glob(self, instrument_id: int, timeframe: Timeframe) -> str:
        """Glob for one instrument/timeframe, safe to pass to DuckDB."""
        root = self._silver_root / f"instrument_id={instrument_id}" / f"timeframe={timeframe.value}"
        return (root / "*" / "*" / "*.parquet").as_posix()

    def silver_all_glob(self, timeframe: Timeframe) -> str:
        root = self._silver_root / "instrument_id=*" / f"timeframe={timeframe.value}"
        return (root / "*" / "*" / "*.parquet").as_posix()

    def bronze_files(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        *,
        providers: Sequence[str] | None = None,
    ) -> list[Path]:
        providers_root = self._bronze_root
        if providers is None:
            provider_dirs = sorted(providers_root.glob("provider=*"))
        else:
            provider_dirs = [providers_root / f"provider={provider}" for provider in providers]
        files: list[Path] = []
        for provider_dir in provider_dirs:
            partition = (
                provider_dir / f"instrument_id={instrument_id}" / f"timeframe={timeframe.value}"
            )
            files.extend(sorted(partition.glob("year=*/month=*/*.parquet")))
        return files

    def silver_files(self, instrument_id: int, timeframe: Timeframe) -> list[Path]:
        root = self._silver_root / f"instrument_id={instrument_id}" / f"timeframe={timeframe.value}"
        return sorted(root.glob("year=*/month=*/*.parquet"))

    def has_silver(self, instrument_id: int, timeframe: Timeframe) -> bool:
        return bool(self.silver_files(instrument_id, timeframe))

    # -- bronze -------------------------------------------------------------

    def write_bronze(
        self,
        *,
        instrument_id: int,
        timeframe: Timeframe,
        provider: str,
        provider_symbol: str,
        bars: Sequence[Bar],
        volume_unit: str,
        is_delayed: bool,
        ingested_at: datetime | None = None,
    ) -> list[Path]:
        """Append a new immutable batch. One file per calendar month."""
        if not bars:
            return []
        stamp = ingested_at or datetime.now(UTC)
        table = pa.table(
            {
                "instrument_id": pa.array([bar.instrument_id for bar in bars], type=pa.int32()),
                "ts": pa.array([bar.ts for bar in bars], type=pa.timestamp("ms", tz="UTC")),
                "open": pa.array([bar.open for bar in bars], type=pa.float64()),
                "high": pa.array([bar.high for bar in bars], type=pa.float64()),
                "low": pa.array([bar.low for bar in bars], type=pa.float64()),
                "close": pa.array([bar.close for bar in bars], type=pa.float64()),
                "volume": pa.array([bar.volume for bar in bars], type=pa.float64()),
                "is_closed": pa.array([bar.is_closed for bar in bars], type=pa.bool_()),
                "provider_symbol": pa.array([provider_symbol] * len(bars), type=pa.string()),
                "source": pa.array([provider] * len(bars), type=pa.string()),
                "is_delayed": pa.array([is_delayed] * len(bars), type=pa.bool_()),
                "volume_unit": pa.array([volume_unit] * len(bars), type=pa.string()),
                "ingested_at": pa.array([stamp] * len(bars), type=pa.timestamp("ms", tz="UTC")),
            },
            schema=BRONZE_SCHEMA,
        )

        written: list[Path] = []
        for month_table in _split_by_month(table):
            moment = _first_ts(month_table)
            directory = self.bronze_partition_dir(provider, instrument_id, timeframe, moment)
            path = directory / f"part-{uuid4().hex}.parquet"
            _write_atomic(month_table, path)
            written.append(path)
        return written

    def read_bronze(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        *,
        providers: Sequence[str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pl.DataFrame:
        files = self.bronze_files(instrument_id, timeframe, providers=providers)
        if not files:
            return _to_frame(BRONZE_SCHEMA.empty_table()).sort("ts")
        table = pq.read_table(files, schema=BRONZE_SCHEMA)
        frame = _to_frame(table)
        if start is not None:
            frame = frame.filter(pl.col("ts") >= _utc(start))
        if end is not None:
            frame = frame.filter(pl.col("ts") <= _utc(end))
        # bronze keeps every download; the reader de-duplicates by (source, ts).
        return (
            frame.sort(["source", "ts", "ingested_at"])
            .unique(subset=["source", "ts"], keep="last", maintain_order=True)
            .sort("ts")
        )

    # -- silver -------------------------------------------------------------

    def rebuild_silver(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        sources: Sequence[SourceSpec],
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> SilverBuild:
        """Merge bronze of all sources into the canonical series (SPEC §9.7)."""
        bronze = self.read_bronze(instrument_id, timeframe, start=start, end=end)
        if bronze.is_empty():
            return SilverBuild(
                instrument_id=instrument_id,
                timeframe=timeframe,
                rows=0,
                partitions=(),
                sources_used=(),
                fallback_rows=0,
                conflicts=0,
                max_conflict_pct=0.0,
            )

        priority_map = {spec.provider: index for index, spec in enumerate(sources)}
        primary_provider = sources[0].provider if sources else None

        ranked = bronze.with_columns(
            pl.col("source")
            .replace_strict(priority_map, default=len(priority_map), return_dtype=pl.Int32)
            .alias("_rank")
        )
        winners = (
            ranked.sort(["ts", "_rank"])
            .unique(subset=["ts"], keep="first", maintain_order=True)
            .sort("ts")
        )

        conflicts, max_conflict_pct = _measure_conflicts(ranked, winners)
        winners = winners.with_columns(
            (pl.col("source") != (primary_provider or "")).alias("filled_from_fallback")
        )

        silver = winners.select(SILVER_COLUMNS)
        table = silver.to_arrow().cast(SILVER_SCHEMA)
        partitions: list[str] = []
        for month_table in _split_by_month(table):
            moment = _first_ts(month_table)
            directory = self.silver_partition_dir(instrument_id, timeframe, moment)
            # Stable name: the whole partition is replaced atomically.
            path = directory / "part-0.parquet"
            _write_atomic(month_table, path)
            partitions.append(path.as_posix())

        sources_used = tuple(
            sorted(str(source) for source in silver.get_column("source").unique().to_list())
        )
        fallback_rows = int(silver.get_column("filled_from_fallback").sum() or 0)
        return SilverBuild(
            instrument_id=instrument_id,
            timeframe=timeframe,
            rows=silver.height,
            partitions=tuple(partitions),
            sources_used=sources_used,
            fallback_rows=fallback_rows,
            conflicts=conflicts,
            max_conflict_pct=max_conflict_pct,
        )

    def write_silver_bars(
        self,
        *,
        instrument_id: int,
        timeframe: Timeframe,
        bars: Sequence[Bar],
        source: str,
        is_delayed: bool,
        volume_unit: str,
    ) -> list[Path]:
        """Replace silver with freshly derived bars (aggregation path)."""
        if not bars:
            return []
        timestamp = datetime.now(UTC)
        table = pa.table(
            {
                "instrument_id": pa.array([bar.instrument_id for bar in bars], type=pa.int32()),
                "ts": pa.array([bar.ts for bar in bars], type=pa.timestamp("ms", tz="UTC")),
                "open": pa.array([bar.open for bar in bars], type=pa.float64()),
                "high": pa.array([bar.high for bar in bars], type=pa.float64()),
                "low": pa.array([bar.low for bar in bars], type=pa.float64()),
                "close": pa.array([bar.close for bar in bars], type=pa.float64()),
                "volume": pa.array([bar.volume for bar in bars], type=pa.float64()),
                "is_closed": pa.array([bar.is_closed for bar in bars], type=pa.bool_()),
                "source": pa.array([source] * len(bars), type=pa.string()),
                "filled_from_fallback": pa.array([False] * len(bars), type=pa.bool_()),
                "is_delayed": pa.array([is_delayed] * len(bars), type=pa.bool_()),
                "volume_unit": pa.array([volume_unit] * len(bars), type=pa.string()),
                "ingested_at": pa.array([timestamp] * len(bars), type=pa.timestamp("ms", tz="UTC")),
            },
            schema=SILVER_SCHEMA,
        ).cast(SILVER_SCHEMA)

        written: list[Path] = []
        for month_table in _split_by_month(table):
            moment = _first_ts(month_table)
            directory = self.silver_partition_dir(instrument_id, timeframe, moment)
            path = directory / "part-0.parquet"
            _write_atomic(month_table, path)
            written.append(path)
        return written

    def append_silver_bar(
        self,
        *,
        instrument_id: int,
        timeframe: Timeframe,
        bar: Bar,
        source: str,
        is_delayed: bool,
        volume_unit: str,
    ) -> Path | None:
        """Append one closed bar to its month partition, deduplicating by ts.

        Silver is normally rebuilt from bronze; realtime bars arrive one at a
        time, so this reads the current month, merges, and atomically replaces
        the partition. Returns None when the bar already exists.
        """
        month_start = bar.ts.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if month_start.month == 12:
            next_month = month_start.replace(year=month_start.year + 1, month=1)
        else:
            next_month = month_start.replace(month=month_start.month + 1)
        existing = self.read_silver(instrument_id, timeframe, start=month_start, end=next_month)
        if not existing.is_empty():
            same = existing.filter(pl.col("ts") == bar.ts)
            if not same.is_empty():
                return None
            merged = [
                Bar(
                    instrument_id=int(row["instrument_id"]),
                    ts=row["ts"],
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=None if row["volume"] is None else float(row["volume"]),
                    is_closed=bool(row["is_closed"]),
                )
                for row in existing.iter_rows(named=True)
            ]
        else:
            merged = []
        merged.append(bar)
        written = self.write_silver_bars(
            instrument_id=instrument_id,
            timeframe=timeframe,
            bars=merged,
            source=source,
            is_delayed=is_delayed,
            volume_unit=volume_unit,
        )
        return written[-1] if written else None

    def read_silver(
        self,
        instrument_id: int,
        timeframe: Timeframe,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> pl.DataFrame:
        files = self.silver_files(instrument_id, timeframe)
        if not files:
            return _to_frame(SILVER_SCHEMA.empty_table()).sort("ts")
        frame = _to_frame(pq.read_table(files, schema=SILVER_SCHEMA))
        if start is not None:
            frame = frame.filter(pl.col("ts") >= _utc(start))
        if end is not None:
            frame = frame.filter(pl.col("ts") <= _utc(end))
        return frame.sort("ts").unique(subset=["ts"], keep="last", maintain_order=True)

    def latest_source(self, instrument_id: int, timeframe: Timeframe) -> str | None:
        files = self.silver_files(instrument_id, timeframe)
        if not files:
            return None
        frame = pl.read_parquet(files[-1], columns=["source"])
        if frame.is_empty():
            return None
        return str(frame.get_column("source")[0])

    # -- housekeeping -------------------------------------------------------

    def storage_bytes(self) -> dict[str, int]:
        def total(root: Path) -> int:
            if not root.exists():
                return 0
            return sum(path.stat().st_size for path in root.rglob("*.parquet"))

        return {"bronze_bytes": total(self._bronze_root), "silver_bytes": total(self._silver_root)}


def _to_frame(table: pa.Table) -> pl.DataFrame:
    # polars types rom_arrow as a union; every caller knows it is a table.
    return cast(pl.DataFrame, pl.from_arrow(table))


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


def _write_atomic(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".tmp-{uuid4().hex}-{path.name}")
    try:
        pq.write_table(table, temporary, compression="zstd")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _split_by_month(table: pa.Table) -> list[pa.Table]:
    """One file per (year, month), preserving time order."""
    timestamps = table.column("ts").to_pylist()
    buckets: dict[tuple[int, int], list[int]] = {}
    for index, value in enumerate(timestamps):
        moment = value.astimezone(UTC)
        buckets.setdefault((moment.year, moment.month), []).append(index)
    return [
        table.take(pa.array(indices, type=pa.int64())) for _, indices in sorted(buckets.items())
    ]


def _first_ts(table: pa.Table) -> datetime:
    values: list[Any] = table.column("ts").to_pylist()
    return cast(datetime, values[0]).astimezone(UTC)


def _measure_conflicts(ranked: pl.DataFrame, winners: pl.DataFrame) -> tuple[int, float]:
    """Count timestamps where two sources disagree by more than 0.5% on close."""
    if "close" not in ranked.columns or winners.is_empty():
        return 0, 0.0
    winner_ref = winners.select(
        pl.col("ts"), pl.col("_rank").alias("_winner_rank"), pl.col("close").alias("_winner_close")
    )
    joined = ranked.join(winner_ref, on="ts", how="inner")
    losers = joined.filter(pl.col("_rank") > pl.col("_winner_rank"))
    if losers.is_empty():
        return 0, 0.0
    losers = losers.with_columns(
        ((pl.col("close") - pl.col("_winner_close")).abs() / pl.col("_winner_close")).alias(
            "_rel_diff"
        )
    )
    conflicts = int(losers.filter(pl.col("_rel_diff") > CONFLICT_THRESHOLD).height)
    raw_max = losers.get_column("_rel_diff").max()
    max_pct = float(cast(float, raw_max)) * 100.0 if raw_max is not None else 0.0
    return conflicts, round(max_pct, 4)
