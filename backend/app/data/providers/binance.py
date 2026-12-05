"""Binance spot adapter (SPEC §3 Р4): native REST klines, no ccxt for M1.

`ccxt` stays the declared emergency fallback in the provider chain; the native
endpoint is preferred because it is faster and has no extra dependency.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import httpx

from app.data.providers.base import HttpProvider, ProviderInfo, SymbolNotSupportedError
from app.models.market import ProviderCapabilities, RawBar, Timeframe

_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M5: "5m",
    Timeframe.M15: "15m",
    Timeframe.M30: "30m",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1d",
    Timeframe.W1: "1w",
    Timeframe.MN1: "1M",
}
_MAX_PAGE = 1000


class BinanceProvider(HttpProvider):
    provider_id = "binance"

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url="https://api.binance.com",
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
                self.provider_id, f"no Binance interval for {timeframe.value}"
            )

        bars: list[RawBar] = []
        cursor = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        while cursor < end_ms:
            payload = self.get_json(
                "/api/v3/klines",
                {
                    "symbol": symbol.upper(),
                    "interval": interval,
                    "startTime": cursor,
                    "endTime": end_ms,
                    "limit": _MAX_PAGE,
                },
                allow_404=True,
            )
            if payload is None:
                raise SymbolNotSupportedError(self.provider_id, f"unknown symbol {symbol}")
            page = _parse_klines(payload, self.provider_id)
            if not page:
                break
            bars.extend(page)
            if limit is not None and len(bars) >= limit:
                return bars[-limit:]
            if len(page) < _MAX_PAGE:
                break
            cursor = int(page[-1].ts.timestamp() * 1000) + 1
        return bars[-limit:] if limit is not None else bars

    def health(self) -> tuple[bool, str]:
        try:
            self.get_json("/api/v3/ping")
        except Exception as exc:
            return False, str(exc)
        return True, "reachable"


def _parse_klines(payload: object, provider: str) -> list[RawBar]:
    if not isinstance(payload, list):
        return []
    bars: list[RawBar] = []
    for entry in payload:
        row = cast(list[object], entry) if isinstance(entry, list) else None
        if row is None or len(row) < 7:
            continue
        try:
            open_time = int(cast(int, row[0]))
            close_time = int(cast(int, row[6]))
            bars.append(
                RawBar(
                    ts=datetime.fromtimestamp(open_time / 1000, tz=UTC),
                    open=float(cast(float, row[1])),
                    high=float(cast(float, row[2])),
                    low=float(cast(float, row[3])),
                    close=float(cast(float, row[4])),
                    volume=float(cast(float, row[5])),
                    is_closed=datetime.fromtimestamp(close_time / 1000, tz=UTC) < datetime.now(UTC),
                )
            )
        except (TypeError, ValueError):
            continue
    return bars
