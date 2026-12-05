"""T-Bank Invest API market data (RU equities).

Official REST endpoint, Bearer token. T-Bank is primary for `ru_stocks`; MOEX ISS
stays the fallback. Candles are requested per instrument via `GetCandles`, with
ticker -> FIGI resolved once from `InstrumentsService/Shares`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import cast

import httpx

from app.data.providers.base import (
    HttpProvider,
    ProviderInfo,
    ProviderUnavailableError,
    SymbolNotSupportedError,
)
from app.models.market import ProviderCapabilities, RawBar, Timeframe

API_ROOT = "https://invest-public-api.tinkoff.ru/rest/tinkoff.public.invest.api.contract.v1"

_INTERVALS: dict[Timeframe, str] = {
    Timeframe.M1: "CANDLE_INTERVAL_1_MIN",
    Timeframe.M5: "CANDLE_INTERVAL_5_MIN",
    Timeframe.M15: "CANDLE_INTERVAL_15_MIN",
    Timeframe.M30: "CANDLE_INTERVAL_30_MIN",
    Timeframe.H1: "CANDLE_INTERVAL_HOUR",
    Timeframe.H4: "CANDLE_INTERVAL_4_HOUR",
    Timeframe.D1: "CANDLE_INTERVAL_DAY",
    Timeframe.W1: "CANDLE_INTERVAL_WEEK",
    Timeframe.MN1: "CANDLE_INTERVAL_MONTH",
}

#: Maximum request span per interval; the API caps candle history per call.
_MAX_SPAN = {
    Timeframe.M1: timedelta(days=1),
    Timeframe.M5: timedelta(days=7),
    Timeframe.M15: timedelta(days=30),
    Timeframe.M30: timedelta(days=30),
    Timeframe.H1: timedelta(days=90),
    Timeframe.H4: timedelta(days=365),
    Timeframe.D1: timedelta(days=365),
    Timeframe.W1: timedelta(days=1825),
    Timeframe.MN1: timedelta(days=3650),
}


class TbankProvider(HttpProvider):
    provider_id = "tbank"

    def __init__(
        self,
        token: str,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        verify_tls: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            base_url=API_ROOT,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            verify_tls=verify_tls,
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            transport=transport,
        )
        self._shares: dict[str, str] | None = None
        self.info = ProviderInfo(
            id=self.provider_id,
            kind="market_data",
            capabilities=ProviderCapabilities(
                timeframes=tuple(_INTERVALS),
                realtime=False,
                delayed=False,
                trade=False,
            ),
        )

    def _resolve(self, symbol: str) -> str:
        if self._shares is None:
            payload = self.post_json(
                ".InstrumentsService/Shares",
                {"instrumentStatus": "INSTRUMENT_STATUS_BASE"},
            )
            document = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
            instruments = document.get("instruments")
            if not isinstance(instruments, list):
                raise ProviderUnavailableError(self.provider_id, "shares payload lost instruments")
            resolved: dict[str, str] = {}
            for row in instruments:
                if not isinstance(row, dict):
                    continue
                ticker = str(row.get("ticker") or "").upper()
                figi = str(row.get("figi") or "")
                if not ticker or not figi:
                    continue
                # Prefer the main board when a ticker exists in several classes.
                if ticker not in resolved or row.get("classCode") == "TQBR":
                    resolved[ticker] = figi
            self._shares = resolved
        upper = symbol.upper()
        resolved_figi = self._shares.get(upper) or self._shares.get(upper.split(":")[-1])
        if resolved_figi is None:
            raise SymbolNotSupportedError(self.provider_id, f"unknown ticker {symbol}")
        return resolved_figi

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
            raise SymbolNotSupportedError(self.provider_id, f"{timeframe.value} is not supported")
        figi = self._resolve(symbol)
        start_utc = start.replace(tzinfo=UTC) if start.tzinfo is None else start.astimezone(UTC)
        end_utc = end.replace(tzinfo=UTC) if end.tzinfo is None else end.astimezone(UTC)
        span = _MAX_SPAN[timeframe]
        bars: list[RawBar] = []
        cursor = start_utc
        while cursor < end_utc:
            chunk_end = min(cursor + span, end_utc)
            payload = self.post_json(
                ".MarketDataService/GetCandles",
                {
                    "figi": figi,
                    "from": cursor.isoformat().replace("+00:00", "Z"),
                    "to": chunk_end.isoformat().replace("+00:00", "Z"),
                    "interval": interval,
                },
            )
            bars.extend(_parse_candles(payload, self.provider_id))
            if limit is not None and len(bars) >= limit:
                return sorted(bars, key=lambda bar: bar.ts)[:limit]
            cursor = chunk_end
        unique = {bar.ts: bar for bar in bars}
        return sorted(unique.values(), key=lambda bar: bar.ts)

    def health(self) -> tuple[bool, str]:
        try:
            self._resolve("SBER")
        except Exception as exc:  # pragma: no cover - network dependent
            return False, str(exc)
        return True, "reachable"


def _quotation(value: object) -> float:
    if not isinstance(value, dict):
        return 0.0
    units = value.get("units", "0")
    nano = value.get("nano", 0)
    return float(units or 0) + float(nano or 0) / 1_000_000_000


def _parse_candles(payload: object, provider: str) -> list[RawBar]:
    document = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    candles = document.get("candles")
    if not isinstance(candles, list):
        return []
    parsed: list[RawBar] = []
    for row in candles:
        if not isinstance(row, dict):
            continue
        moment = row.get("time")
        if not isinstance(moment, str):
            continue
        try:
            ts = datetime.fromisoformat(moment.replace("Z", "+00:00"))
        except ValueError:
            continue
        volume = row.get("volume")
        parsed.append(
            RawBar(
                ts=ts,
                open=_quotation(row.get("open")),
                high=_quotation(row.get("high")),
                low=_quotation(row.get("low")),
                close=_quotation(row.get("close")),
                volume=float(str(volume)) if volume not in (None, "") else None,
                is_closed=bool(row.get("isComplete", True)),
            )
        )
    return parsed


__all__ = ["TbankProvider"]
