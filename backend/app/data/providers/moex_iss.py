"""MOEX ISS adapter — Russian equities (SPEC §3 Р13, §6).

Official REST, no key. ISS returns candles with a naive `begin` in Moscow time;
Russia has no DST since 2014, so a fixed UTC+3 conversion is exact. ISS serves
intervals 1/10/60/1440/7/31 minutes-days: 5m/15m/30m are **not** requested but
aggregated from 1m (FR-2).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import httpx

from app.data.providers.base import (
    HttpProvider,
    ProviderInfo,
    ProviderUnavailableError,
    SymbolNotSupportedError,
)
from app.models.market import ProviderCapabilities, RawBar, Timeframe

MOEX_MSK = timezone(timedelta(hours=3), name="MSK")
MOEX_BOARD = "TQBR"
#: ISS candle intervals: minutes for intraday, days for 1w/1M.
_INTERVALS: dict[Timeframe, int] = {
    Timeframe.M1: 1,
    Timeframe.H1: 60,
    Timeframe.D1: 24,
    Timeframe.W1: 7,
    Timeframe.MN1: 31,
}
_PAGE_SIZE = 500


class MoexIssProvider(HttpProvider):
    provider_id = "moex_iss"

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url="https://iss.moex.com",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            verify_tls=verify_tls,
            headers={"Accept": "application/json"},
            transport=transport,
        )
        self.info = ProviderInfo(
            id=self.provider_id,
            kind="market_data",
            capabilities=ProviderCapabilities(
                timeframes=(Timeframe.M1, Timeframe.H1, Timeframe.D1, Timeframe.W1, Timeframe.MN1),
                realtime=False,
                delayed=False,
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
                self.provider_id, f"{timeframe.value} is not an ISS interval (aggregate from 1m)"
            )
        path = (
            f"/iss/engines/stock/markets/shares/boards/{MOEX_BOARD}"
            f"/securities/{symbol}/candles.json"
        )
        bars: list[RawBar] = []
        offset = 0
        while True:
            payload = self.get_json(
                path,
                {
                    "interval": interval,
                    "from": start.astimezone(MOEX_MSK).date().isoformat(),
                    "till": end.astimezone(MOEX_MSK).date().isoformat(),
                    "start": offset,
                },
                allow_404=True,
            )
            if payload is None:
                raise SymbolNotSupportedError(self.provider_id, f"unknown symbol {symbol}")
            page = _parse_candles(payload, self.provider_id)
            bars.extend(page)
            if limit is not None and len(bars) >= limit:
                return bars[:limit]
            if len(page) < _PAGE_SIZE:
                return bars
            offset += _PAGE_SIZE

    def health(self) -> tuple[bool, str]:
        try:
            payload = self.get_json(
                f"/iss/engines/stock/markets/shares/boards/{MOEX_BOARD}/securities.json",
                {"iss.meta": "off"},
            )
        except (ProviderUnavailableError, SymbolNotSupportedError) as exc:
            return False, str(exc)
        return payload is not None, "reachable"


def _parse_candles(payload: object, provider: str) -> list[RawBar]:
    document = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    candles = document.get("candles")
    if not isinstance(candles, dict):
        return []
    block = cast(dict[str, object], candles)
    columns = block.get("columns")
    rows = block.get("data")
    if not isinstance(columns, list) or not isinstance(rows, list):
        return []
    index = {str(name): position for position, name in enumerate(columns)}
    required = {"open", "high", "low", "close", "volume", "begin", "end"}
    if not required <= set(index):
        raise ProviderUnavailableError(provider, "ISS candles payload lost its columns")

    parsed: list[RawBar] = []
    for row in rows:
        if not isinstance(row, list):
            continue
        try:
            begin = _parse_msk(row[index["begin"]])
            end = _parse_msk(row[index["end"]])
            parsed.append(
                RawBar(
                    ts=begin,
                    open=float(row[index["open"]]),
                    high=float(row[index["high"]]),
                    low=float(row[index["low"]]),
                    close=float(row[index["close"]]),
                    volume=_maybe_float(row[index["volume"]]),
                    is_closed=end <= datetime.now(UTC),
                )
            )
        except (TypeError, ValueError, KeyError):
            continue
    return parsed


def _parse_msk(value: object) -> datetime:
    if not isinstance(value, str):
        raise TypeError(value)
    naive = datetime.fromisoformat(value)
    return naive.replace(tzinfo=MOEX_MSK).astimezone(UTC)


def _maybe_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        return float(value)
    return None
