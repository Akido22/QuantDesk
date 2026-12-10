from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from app.data.parquet_store import ParquetStore
from app.models.market import Bar, Timeframe
from app.services.realtime import (
    parse_bybit_kline,
    parse_kline,
    parse_mt5_latest,
)


def _bar(instrument_id: int, ts: datetime) -> Bar:
    return Bar(
        instrument_id=instrument_id,
        ts=ts,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=10.0,
        is_closed=True,
    )


def test_parse_closed_kline() -> None:
    payload = {
        "k": {
            "x": True,
            "t": 1767225600000,
            "o": "100.0",
            "h": "101.0",
            "l": "99.0",
            "c": "100.5",
            "v": "10.0",
        }
    }
    bar = parse_kline(payload, 1, Timeframe.H1)
    assert bar is not None
    assert bar.close == 100.5
    assert bar.is_closed is True
    assert bar.ts.tzinfo is not None


def test_open_kline_is_ignored() -> None:
    payload = {"k": {"x": False, "t": 1, "o": "1", "h": "1", "l": "1", "c": "1", "v": "1"}}
    assert parse_kline(payload, 1, Timeframe.H1) is None


def test_append_silver_bar_deduplicates(tmp_path: Path) -> None:
    store = ParquetStore(tmp_path)
    first = _bar(1, datetime(2026, 12, 1, tzinfo=UTC))
    store.write_silver_bars(
        instrument_id=1,
        timeframe=Timeframe.H1,
        bars=[first],
        source="binance",
        is_delayed=False,
        volume_unit="base",
    )
    second = _bar(1, datetime(2026, 12, 1, 1, tzinfo=UTC))
    assert (
        store.append_silver_bar(
            instrument_id=1,
            timeframe=Timeframe.H1,
            bar=second,
            source="binance",
            is_delayed=False,
            volume_unit="base",
        )
        is not None
    )
    assert store.read_silver(1, Timeframe.H1).height == 2
    assert (
        store.append_silver_bar(
            instrument_id=1,
            timeframe=Timeframe.H1,
            bar=second,
            source="binance",
            is_delayed=False,
            volume_unit="base",
        )
        is None
    )


def test_parse_bybit_closed_kline() -> None:
    payload = {
        "confirm": True,
        "start": 1767225600000,
        "open": "100.0",
        "high": "101.0",
        "low": "99.0",
        "close": "100.5",
        "volume": "10.0",
    }
    bar = parse_bybit_kline(payload, 1)
    assert bar is not None
    assert bar.close == 100.5
    assert bar.is_closed is True


def test_parse_bybit_open_kline_is_ignored() -> None:
    assert parse_bybit_kline({"confirm": False}, 1) is None


def test_mt5_latest_skips_current_bar() -> None:
    payload = {
        "bars": [
            {
                "ts": "2026-12-10T11:00:00+00:00",
                "open": 1.0,
                "high": 1.1,
                "low": 0.9,
                "close": 1.05,
                "volume": 10,
            },
            {
                "ts": "2026-12-10T12:00:00+00:00",
                "open": 1.05,
                "high": 1.2,
                "low": 1.0,
                "close": 1.1,
                "volume": 5,
            },
        ]
    }
    now = datetime(2026, 12, 10, 12, 30, tzinfo=UTC)
    bar = parse_mt5_latest(payload, Timeframe.H1, now)
    assert bar is not None
    assert bar.ts.hour == 11
    assert bar.close == 1.05


def test_mt5_latest_empty_when_only_current() -> None:
    payload = {
        "bars": [
            {
                "ts": "2026-12-10T12:00:00+00:00",
                "open": 1,
                "high": 1,
                "low": 1,
                "close": 1,
                "volume": 1,
            }
        ]
    }
    assert (
        parse_mt5_latest(payload, Timeframe.H1, datetime(2026, 12, 10, 12, 30, tzinfo=UTC)) is None
    )
