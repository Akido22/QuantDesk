"""Bybit spot adapter: public REST klines (no API key).

Used as primary crypto market data (ADR-031); Binance remains fallback.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import httpx

from app.data.providers.base import HttpProvider, ProviderInfo, SymbolNotSupportedError
from app.models.market import ProviderCapabilities, RawBar, Timeframe

_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "1",
    Timeframe.M5: "5",
    Timeframe.M15: "15",
    Timeframe.M30: "30",
    Timeframe.H1: "60",
    Timeframe.H4: "240",
    Timeframe.D1: "D",
    Timeframe.W1: "W",
    Timeframe.MN1: "M",
}
_MAX_PAGE = 1000


class BybitProvider(HttpProvider):
    provider_id = "bybit"

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url="https://api.bybit.com",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            headers={"Accept": "application/json"},
            transport=transport,
        )
        self.info = ProviderInfo(
            id=self.provider_id,
            kind="both",
            capabilities=ProviderCapabilities(
                timeframes=tuple(_INTERVALS),
                realtime=True,
                delayed=False,
                trade=True,
            ),
        )

    def get_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        *,
        limit: int | None = None,
    ) -> list[RawBar]:
        interval = _INTERVALS.get(timeframe)
        if interval is None:
            raise SymbolNotSupportedError(
                self.provider_id, f"no Bybit interval for {timeframe.value}"
            )
        bars: list[RawBar] = []
        cursor_end = int(end.timestamp() * 1000)
        start_ms = int(start.timestamp() * 1000)
        while cursor_end > start_ms:
            payload = self.get_json(
                "/v5/market/kline",
                {
                    "category": "spot",
                    "symbol": symbol.upper(),
                    "interval": interval,
                    "start": start_ms,
                    "end": cursor_end,
                    "limit": _MAX_PAGE,
                },
            )
            page = _parse_klines(payload, self.provider_id, timeframe)
            if not page:
                break
            bars.extend(page)
            oldest = int(page[-1].ts.timestamp() * 1000)
            if len(page) < _MAX_PAGE or oldest <= start_ms:
                break
            cursor_end = oldest - 1
        unique = {bar.ts: bar for bar in bars}
        ordered = sorted(unique.values(), key=lambda bar: bar.ts)
        if limit is not None:
            return ordered[-limit:]
        return ordered

    def health(self) -> tuple[bool, str]:
        try:
            self.get_json(
                "/v5/market/kline",
                {"category": "spot", "symbol": "BTCUSDT", "interval": "60", "limit": 1},
            )
        except Exception as exc:
            return False, str(exc)
        return True, "reachable"


def _parse_klines(payload: object, provider: str, timeframe: Timeframe) -> list[RawBar]:
    document = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    result = document.get("result")
    if not isinstance(result, dict):
        return []
    rows = cast(dict[str, object], result).get("list")
    if not isinstance(rows, list):
        return []
    now = datetime.now(UTC)
    bars: list[RawBar] = []
    for entry in rows:
        row = cast(list[object], entry) if isinstance(entry, list) else None
        if row is None or len(row) < 6:
            continue
        try:
            moment = datetime.fromtimestamp(int(cast(int, row[0])) / 1000, tz=UTC)
            bars.append(
                RawBar(
                    ts=moment,
                    open=float(cast(float, row[1])),
                    high=float(cast(float, row[2])),
                    low=float(cast(float, row[3])),
                    close=float(cast(float, row[4])),
                    volume=float(cast(float, row[5])),
                    is_closed=moment.timestamp() + timeframe.seconds <= now.timestamp(),
                )
            )
        except (TypeError, ValueError):
            continue
    return bars
