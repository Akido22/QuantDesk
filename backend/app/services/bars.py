"""Shared silver -> bar events conversion (backtest, optimization, future paper)."""

from __future__ import annotations

from datetime import UTC, datetime

import polars as pl

from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from engine.events import BarEvent


def bars_from_frame(instrument_id: int, frame: pl.DataFrame) -> list[BarEvent]:
    if frame.is_empty():
        return []
    selected = frame.filter(frame.get_column("is_closed")).select(
        ["ts", "open", "high", "low", "close", "volume"]
    )
    bars: list[BarEvent] = []
    for row in selected.iter_rows(named=True):
        moment = row["ts"]
        if not isinstance(moment, datetime):
            continue
        bars.append(
            BarEvent(
                instrument_id=instrument_id,
                ts=moment.astimezone(UTC),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=None if row["volume"] is None else float(row["volume"]),
            )
        )
    return bars


def load_bars(
    store: ParquetStore,
    instrument_id: int,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
) -> list[BarEvent]:
    frame = store.read_silver(instrument_id, timeframe, start=start, end=end)
    return bars_from_frame(instrument_id, frame)
