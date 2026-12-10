"""Binance realtime closed bars (ADR-029).

One combined WebSocket per batch of streams. On a closed kline the bar is
appended to silver and broadcast to browsers; periodic REST refresh remains the
fallback when the socket is unavailable.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import websockets
from starlette.concurrency import run_in_threadpool

from app.data.parquet_store import ParquetStore
from app.models.market import Bar, Timeframe
from app.repositories.instruments import InstrumentRepository
from app.services.hub import ConnectionManager

logger = logging.getLogger(__name__)

BINANCE_WS = "wss://stream.binance.com:9443/stream?streams="
BYBIT_WS = "wss://stream.bybit.com/v5/public/spot"
INTERVALS: dict[Timeframe, str] = {
    Timeframe.M15: "15m",
    Timeframe.H1: "1h",
}
MAX_STREAMS = 120


def parse_kline(payload: dict[str, Any], instrument_id: int, timeframe: Timeframe) -> Bar | None:
    kline = payload.get("k")
    if not isinstance(kline, dict):
        return None
    if not bool(kline.get("x")):
        return None
    try:
        ts = datetime.fromtimestamp(int(kline["t"]) / 1000, tz=UTC)
        return Bar(
            instrument_id=instrument_id,
            ts=ts,
            open=float(kline["o"]),
            high=float(kline["h"]),
            low=float(kline["l"]),
            close=float(kline["c"]),
            volume=float(kline["v"]),
            is_closed=True,
        )
    except (KeyError, TypeError, ValueError):
        return None


class RealtimeMarketStream:
    def __init__(
        self,
        *,
        store: ParquetStore,
        instruments: InstrumentRepository,
        hub: ConnectionManager,
        timeframes: Iterable[Timeframe] = (Timeframe.M15, Timeframe.H1),
    ) -> None:
        self._store = store
        self._instruments = instruments
        self._hub = hub
        self._timeframes = tuple(timeframes)

    def subscriptions(self) -> dict[str, tuple[int, Timeframe]]:
        result: dict[str, tuple[int, Timeframe]] = {}
        for instrument in self._instruments.list_active():
            source = next(
                (item for item in instrument.sources if item.provider == "binance"),
                None,
            )
            if source is None:
                continue
            symbol = source.provider_symbol.lower()
            for timeframe in self._timeframes:
                if not self._store.has_silver(instrument.id, timeframe):
                    continue
                stream = f"{symbol}@kline_{INTERVALS[timeframe]}"
                result[stream] = (instrument.id, timeframe)
        return result

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            subscriptions = await run_in_threadpool(self.subscriptions)
            if not subscriptions:
                await self._wait(stop_event, 30)
                continue
            streams = list(subscriptions)
            for start in range(0, len(streams), MAX_STREAMS):
                batch = streams[start : start + MAX_STREAMS]
                mapping = {name: subscriptions[name] for name in batch}
                if stop_event.is_set():
                    return
                await self._run_batch(batch, mapping, stop_event)

    async def _run_batch(
        self,
        streams: list[str],
        mapping: dict[str, tuple[int, Timeframe]],
        stop_event: asyncio.Event,
    ) -> None:
        url = BINANCE_WS + "/".join(streams)
        try:
            async with websockets.connect(url, ping_interval=20, ping_timeout=20) as socket:
                logger.info("realtime binance connected", extra={"streams": len(streams)})
                while not stop_event.is_set():
                    try:
                        raw = await asyncio.wait_for(socket.recv(), timeout=30)
                    except TimeoutError:
                        continue
                    await self._handle(raw, mapping)
        except Exception:
            logger.warning("realtime binance disconnected; retrying", exc_info=True)
            await self._wait(stop_event, 5)

    async def _handle(self, raw: str | bytes, mapping: dict[str, tuple[int, Timeframe]]) -> None:
        try:
            message = cast(dict[str, Any], json.loads(raw))
        except (json.JSONDecodeError, TypeError):
            return
        stream = message.get("stream")
        data = message.get("data")
        if not isinstance(stream, str) or not isinstance(data, dict):
            return
        target = mapping.get(stream)
        if target is None:
            return
        instrument_id, timeframe = target
        bar = parse_kline(data, instrument_id, timeframe)
        if bar is None:
            return
        try:
            path = await run_in_threadpool(
                self._store.append_silver_bar,
                instrument_id=instrument_id,
                timeframe=timeframe,
                bar=bar,
                source="binance",
                is_delayed=False,
                volume_unit="base",
            )
        except Exception:
            logger.exception("realtime bar persist failed")
            return
        if path is None:
            return
        await self._hub.broadcast(
            {
                "type": "bar",
                "data": {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe.value,
                    "ts": bar.ts.isoformat(),
                    "open": bar.open,
                    "high": bar.high,
                    "low": bar.low,
                    "close": bar.close,
                    "volume": bar.volume,
                    "source": "binance",
                    "is_closed": True,
                },
            }
        )

    @staticmethod
    async def _wait(stop_event: asyncio.Event, seconds: float) -> None:
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=seconds)
        except TimeoutError:
            return


class BybitMarketStream:
    """Bybit spot public klines; same persist/broadcast contract as Binance."""

    def __init__(
        self,
        *,
        store: ParquetStore,
        instruments: InstrumentRepository,
        hub: ConnectionManager,
        timeframes: Iterable[Timeframe] = (Timeframe.M15, Timeframe.H1),
    ) -> None:
        self._store = store
        self._instruments = instruments
        self._hub = hub
        self._timeframes = tuple(timeframes)

    def subscriptions(self) -> dict[str, tuple[int, Timeframe]]:
        result: dict[str, tuple[int, Timeframe]] = {}
        for instrument in self._instruments.list_active():
            source = next(
                (item for item in instrument.sources if item.provider == "bybit"),
                None,
            )
            if source is None:
                continue
            symbol = source.provider_symbol.upper()
            for timeframe in self._timeframes:
                if not self._store.has_silver(instrument.id, timeframe):
                    continue
                interval = "15" if timeframe is Timeframe.M15 else "60"
                result[f"kline.{interval}.{symbol}"] = (instrument.id, timeframe)
        return result

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            subscriptions = await run_in_threadpool(self.subscriptions)
            if not subscriptions:
                await self._wait(stop_event, 30)
                continue
            topics = list(subscriptions)
            if stop_event.is_set():
                return
            await self._run_batch(topics, subscriptions, stop_event)

    async def _run_batch(
        self,
        topics: list[str],
        mapping: dict[str, tuple[int, Timeframe]],
        stop_event: asyncio.Event,
    ) -> None:
        try:
            async with websockets.connect(BYBIT_WS, ping_interval=None) as socket:
                logger.info("realtime bybit connected", extra={"topics": len(topics)})
                for start in range(0, len(topics), 10):
                    chunk = topics[start : start + 10]
                    await socket.send(json.dumps({"op": "subscribe", "args": chunk}))
                    await asyncio.sleep(0.2)
                ping_task = asyncio.create_task(self._ping(socket, stop_event))
                try:
                    while not stop_event.is_set():
                        try:
                            raw = await asyncio.wait_for(socket.recv(), timeout=30)
                        except TimeoutError:
                            continue
                        await self._handle(raw, mapping)
                finally:
                    ping_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await ping_task
        except Exception:
            logger.warning("realtime bybit disconnected; retrying", exc_info=True)
            await self._wait(stop_event, 5)

    async def _ping(self, socket: Any, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            await asyncio.sleep(20)
            try:
                await socket.send(json.dumps({"op": "ping"}))
            except Exception:
                return

    async def _handle(self, raw: str | bytes, mapping: dict[str, tuple[int, Timeframe]]) -> None:
        try:
            message = cast(dict[str, Any], json.loads(raw))
        except (json.JSONDecodeError, TypeError):
            return
        topic = message.get("topic")
        data = message.get("data")
        if not isinstance(topic, str) or not isinstance(data, list):
            return
        target = mapping.get(topic)
        if target is None:
            return
        instrument_id, timeframe = target
        for entry in data:
            if not isinstance(entry, dict):
                continue
            bar = parse_bybit_kline(entry, instrument_id)
            if bar is None:
                continue
            try:
                path = await run_in_threadpool(
                    self._store.append_silver_bar,
                    instrument_id=instrument_id,
                    timeframe=timeframe,
                    bar=bar,
                    source="bybit",
                    is_delayed=False,
                    volume_unit="base",
                )
            except Exception:
                logger.exception("realtime bybit bar persist failed")
                continue
            if path is None:
                continue
            await self._hub.broadcast(
                {
                    "type": "bar",
                    "data": {
                        "instrument_id": instrument_id,
                        "timeframe": timeframe.value,
                        "ts": bar.ts.isoformat(),
                        "open": bar.open,
                        "high": bar.high,
                        "low": bar.low,
                        "close": bar.close,
                        "volume": bar.volume,
                        "source": "bybit",
                        "is_closed": True,
                    },
                }
            )

    @staticmethod
    async def _wait(stop_event: asyncio.Event, seconds: float) -> None:
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=seconds)
        except TimeoutError:
            return


def parse_bybit_kline(payload: dict[str, Any], instrument_id: int) -> Bar | None:
    if not bool(payload.get("confirm")):
        return None
    try:
        return Bar(
            instrument_id=instrument_id,
            ts=datetime.fromtimestamp(int(payload["start"]) / 1000, tz=UTC),
            open=float(payload["open"]),
            high=float(payload["high"]),
            low=float(payload["low"]),
            close=float(payload["close"]),
            volume=float(payload["volume"]),
            is_closed=True,
        )
    except (KeyError, TypeError, ValueError):
        return None


class Mt5MarketStream:
    """Poll the MT5 bridge for the newest closed M15/H1 bars.

    MT5 itself has no push API through the bridge. Polling every few seconds is
    the smallest reliable realtime layer; periodic refresh remains the fallback.
    """

    def __init__(
        self,
        *,
        store: ParquetStore,
        instruments: InstrumentRepository,
        hub: ConnectionManager,
        bridge_url: str,
        interval_seconds: float = 10.0,
        timeframes: Iterable[Timeframe] = (Timeframe.M15, Timeframe.H1),
    ) -> None:
        self._store = store
        self._instruments = instruments
        self._hub = hub
        self._bridge_url = bridge_url.rstrip("/")
        self._interval = max(5.0, interval_seconds)
        self._timeframes = tuple(timeframes)

    def subscriptions(self) -> dict[tuple[int, Timeframe], str]:
        result: dict[tuple[int, Timeframe], str] = {}
        for instrument in self._instruments.list_active():
            source = next(
                (item for item in instrument.sources if item.provider == "mt5"),
                None,
            )
            if source is None:
                continue
            for timeframe in self._timeframes:
                if self._store.has_silver(instrument.id, timeframe):
                    result[(instrument.id, timeframe)] = source.provider_symbol
        return result

    async def run(self, stop_event: asyncio.Event) -> None:
        logged = False
        async with httpx.AsyncClient(base_url=self._bridge_url, timeout=15.0) as client:
            while not stop_event.is_set():
                subscriptions = await run_in_threadpool(self.subscriptions)
                if not subscriptions:
                    await self._wait(stop_event, 30)
                    continue
                if not logged:
                    logger.info("realtime mt5 polling", extra={"pairs": len(subscriptions)})
                    logged = True
                await self._poll(client, subscriptions)
                await self._wait(stop_event, self._interval)

    async def _poll(
        self, client: httpx.AsyncClient, subscriptions: dict[tuple[int, Timeframe], str]
    ) -> None:
        now = datetime.now(UTC)
        tasks = [
            self._fetch(client, instrument_id, timeframe, symbol, now)
            for (instrument_id, timeframe), symbol in subscriptions.items()
        ]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _fetch(
        self,
        client: httpx.AsyncClient,
        instrument_id: int,
        timeframe: Timeframe,
        symbol: str,
        now: datetime,
    ) -> None:
        start = now - timedelta(seconds=timeframe.seconds * 4)
        try:
            response = await client.get(
                "/bars",
                params={
                    "symbol": symbol,
                    "timeframe": timeframe.value,
                    "start": start.isoformat(),
                    "end": now.isoformat(),
                },
            )
            if response.status_code != 200:
                return
            bar = parse_mt5_latest(response.json(), timeframe, now)
        except (httpx.HTTPError, ValueError, TypeError):
            logger.debug("mt5 realtime poll failed", extra={"symbol": symbol}, exc_info=True)
            return
        if bar is None:
            return
        try:
            path = await run_in_threadpool(
                self._store.append_silver_bar,
                instrument_id=instrument_id,
                timeframe=timeframe,
                bar=bar,
                source="mt5",
                is_delayed=False,
                volume_unit="base",
            )
        except Exception:
            logger.exception("mt5 realtime bar persist failed")
            return
        if path is None:
            return
        await self._hub.broadcast(
            {
                "type": "bar",
                "data": {
                    "instrument_id": instrument_id,
                    "timeframe": timeframe.value,
                    "ts": bar.ts.isoformat(),
                    "open": bar.open,
                    "high": bar.high,
                    "low": bar.low,
                    "close": bar.close,
                    "volume": bar.volume,
                    "source": "mt5",
                    "is_closed": True,
                },
            }
        )

    @staticmethod
    async def _wait(stop_event: asyncio.Event, seconds: float) -> None:
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=seconds)
        except TimeoutError:
            return


def parse_mt5_latest(payload: object, timeframe: Timeframe, now: datetime) -> Bar | None:
    document = cast(dict[str, Any], payload) if isinstance(payload, dict) else {}
    rows = document.get("bars")
    if not isinstance(rows, list) or not rows:
        return None
    closed: list[Bar] = []
    for entry in rows:
        if not isinstance(entry, dict):
            continue
        item = cast(dict[str, Any], entry)
        try:
            ts = datetime.fromisoformat(str(item["ts"]))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
            ts = ts.astimezone(UTC)
            if ts.timestamp() + timeframe.seconds > now.timestamp():
                continue
            closed.append(
                Bar(
                    instrument_id=0,
                    ts=ts,
                    open=float(item["open"]),
                    high=float(item["high"]),
                    low=float(item["low"]),
                    close=float(item["close"]),
                    volume=float(item.get("volume", 0.0) or 0.0),
                    is_closed=True,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    if not closed:
        return None
    closed.sort(key=lambda item: item.ts)
    return closed[-1]


__all__ = [
    "BybitMarketStream",
    "Mt5MarketStream",
    "RealtimeMarketStream",
    "parse_bybit_kline",
    "parse_kline",
    "parse_mt5_latest",
]
