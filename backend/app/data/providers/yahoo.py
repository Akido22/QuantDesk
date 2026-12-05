"""Yahoo Finance adapter (SPEC §3 Р3, Р15).

Uses the public chart JSON directly instead of `yfinance`: one endpoint, no
extra dependency, and the raw OHLC response is exactly what bronze must store
(no adjusted closes — SPEC §9.7 keeps raw prices; splits/dividends are separate
corporate actions). Forex (`EURUSD=X`) has no volume at all: it becomes
`None`, never 0 (FR-2).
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
    Timeframe.D1: "1d",
    Timeframe.W1: "1wk",
    Timeframe.MN1: "1mo",
}


class YahooProvider(HttpProvider):
    provider_id = "yahoo"

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url="https://query1.finance.yahoo.com",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            headers={"Accept": "application/json"},
            transport=transport,
        )
        self.info = ProviderInfo(
            id=self.provider_id,
            kind="market_data",
            capabilities=ProviderCapabilities(
                timeframes=(
                    Timeframe.M1,
                    Timeframe.M5,
                    Timeframe.M15,
                    Timeframe.M30,
                    Timeframe.H1,
                    Timeframe.D1,
                    Timeframe.W1,
                    Timeframe.MN1,
                ),
                realtime=False,
                delayed=True,
                trade=False,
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
                self.provider_id, f"no Yahoo interval for {timeframe.value}"
            )
        payload = self.get_json(
            f"/v8/finance/chart/{symbol}",
            {
                "period1": int(start.timestamp()),
                "period2": int(end.timestamp()),
                "interval": interval,
                "includePrePost": "false",
                "includeAdjustedClose": "false",
                "events": "div,splits",
            },
            allow_404=True,
        )
        if payload is None:
            raise SymbolNotSupportedError(self.provider_id, f"unknown symbol {symbol}")
        bars = _parse_chart(payload, self.provider_id, symbol)
        if limit is not None:
            return bars[-limit:]
        return bars

    def health(self) -> tuple[bool, str]:
        try:
            self.get_json(
                "/v8/finance/chart/AAPL",
                {"range": "1d", "interval": "1d"},
            )
        except Exception as exc:
            return False, str(exc)
        return True, "reachable"


def _parse_chart(payload: object, provider: str, symbol: str) -> list[RawBar]:
    document = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    chart = document.get("chart")
    if not isinstance(chart, dict):
        return []
    block = cast(dict[str, object], chart)
    if block.get("error") is not None:
        raise SymbolNotSupportedError(provider, f"Yahoo error for {symbol}: {block['error']!r}")
    results = block.get("result")
    if not isinstance(results, list) or not results:
        return []
    result = cast(dict[str, object], results[0])
    timestamps = result.get("timestamp")
    indicators = result.get("indicators")
    if not isinstance(timestamps, list) or not isinstance(indicators, dict):
        return []
    quotes = cast(dict[str, object], indicators).get("quote")
    if not isinstance(quotes, list) or not quotes:
        return []
    quote = cast(dict[str, object], quotes[0])

    def series(name: str) -> list[object]:
        values = quote.get(name)
        return values if isinstance(values, list) else []

    opens, highs, lows, closes = series("open"), series("high"), series("low"), series("close")
    volumes = series("volume")
    is_forex = symbol.endswith("=X")

    bars: list[RawBar] = []
    for index, stamp in enumerate(timestamps):
        close = _at(closes, index)
        if close is None:
            continue
        open_ = _at(opens, index)
        high = _at(highs, index)
        low = _at(lows, index)
        if open_ is None or high is None or low is None:
            continue
        moments = (
            datetime.fromtimestamp(int(stamp), tz=UTC) if isinstance(stamp, (int, float)) else None
        )
        if moments is None:
            continue
        volume = None if is_forex else _at(volumes, index)
        bars.append(
            RawBar(
                ts=moments,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
                is_closed=moments < datetime.now(UTC),
            )
        )
    return bars


def _at(values: list[object], index: int) -> float | None:
    if index >= len(values):
        return None
    value = values[index]
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None
