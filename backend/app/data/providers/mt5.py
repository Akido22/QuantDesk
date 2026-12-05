"""MetaTrader 5 adapter: an HTTP client to the isolated `mt5_bridge` process.

The `MetaTrader5` package is never imported here (SPEC §19.9): the bridge owns
the terminal connection, this adapter only speaks HTTP to it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import httpx

from app.data.providers.base import HttpProvider, ProviderInfo, ProviderUnavailableError
from app.models.market import ProviderCapabilities, RawBar, Timeframe


class Mt5BridgeProvider(HttpProvider):
    provider_id = "mt5"

    def __init__(
        self,
        *,
        bridge_url: str = "http://127.0.0.1:6600",
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        symbol_prefix: str = "",
        symbol_suffix: str = "",
    ) -> None:
        super().__init__(
            base_url=bridge_url,
            timeout_seconds=timeout_seconds,
            max_retries=0,
            headers={"Accept": "application/json"},
            transport=transport,
        )
        self._symbol_prefix = symbol_prefix
        self._symbol_suffix = symbol_suffix
        self.info = ProviderInfo(
            id=self.provider_id,
            kind="both",
            capabilities=ProviderCapabilities(
                timeframes=(
                    Timeframe.M1,
                    Timeframe.M5,
                    Timeframe.M15,
                    Timeframe.M30,
                    Timeframe.H1,
                    Timeframe.H4,
                    Timeframe.D1,
                ),
                realtime=False,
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
        available, detail = self.health()
        if not available:
            raise ProviderUnavailableError(self.provider_id, f"bridge unavailable: {detail}")
        payload = self.get_json(
            "/bars",
            {
                "symbol": self._resolve_symbol(symbol),
                "timeframe": timeframe.value,
                "start": start.astimezone(UTC).isoformat(),
                "end": end.astimezone(UTC).isoformat(),
            },
        )
        bars = _parse_bridge_bars(payload, self.provider_id)
        return bars[-limit:] if limit is not None else bars

    def _resolve_symbol(self, symbol: str) -> str:
        resolved = symbol
        if self._symbol_prefix and not resolved.startswith(self._symbol_prefix):
            resolved = self._symbol_prefix + resolved
        if self._symbol_suffix and not resolved.endswith(self._symbol_suffix):
            resolved = resolved + self._symbol_suffix
        return resolved

    def health(self) -> tuple[bool, str]:
        try:
            payload = self.get_json("/healthz")
        except Exception as exc:
            return False, type(exc).__name__
        if not isinstance(payload, dict):
            return False, "unexpected bridge response"
        document = cast(dict[str, object], payload)
        available = bool(document.get("terminal_available"))
        detail = str(document.get("detail") or ("ok" if available else "terminal is not running"))
        return available, detail


def _parse_bridge_bars(payload: object, provider: str) -> list[RawBar]:
    document = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    rows = document.get("bars")
    if not isinstance(rows, list):
        raise ProviderUnavailableError(provider, "bridge response has no bars array")
    bars: list[RawBar] = []
    for entry in rows:
        if not isinstance(entry, dict):
            continue
        item = cast(dict[str, object], entry)
        try:
            moment = datetime.fromisoformat(str(item["ts"]))
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            volume = item.get("volume")
            bars.append(
                RawBar(
                    ts=moment.astimezone(UTC),
                    open=float(cast(float, item["open"])),
                    high=float(cast(float, item["high"])),
                    low=float(cast(float, item["low"])),
                    close=float(cast(float, item["close"])),
                    volume=float(cast(float, volume)) if volume is not None else None,
                    is_closed=bool(item.get("is_closed", True)),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return bars
