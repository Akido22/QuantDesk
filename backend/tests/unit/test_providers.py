from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest

from app.data.providers.base import ProviderUnavailableError, SymbolNotSupportedError
from app.data.providers.binance import BinanceProvider
from app.data.providers.moex_iss import MoexIssProvider
from app.data.providers.mt5 import Mt5BridgeProvider
from app.data.providers.yahoo import YahooProvider
from app.models.market import Timeframe
from tests.support import load_fixture

WINDOW_START = datetime(2026, 10, 1, tzinfo=UTC)
WINDOW_END = datetime(2026, 12, 1, tzinfo=UTC)


def transport(handler: object) -> httpx.MockTransport:
    return httpx.MockTransport(handler)  # type: ignore[arg-type]


def moex_rows(count: int, *, start: datetime | None = None) -> list[list[object]]:
    origin = start or datetime(2026, 10, 1, 6, 0)  # noqa: DTZ001 - MSK wall clock, as ISS sends it
    rows: list[list[object]] = []
    for index in range(count):
        begin = origin + timedelta(hours=index)
        end = begin + timedelta(minutes=59, seconds=59)
        rows.append(
            [
                100.0 + index,
                101.0 + index,
                102.0 + index,
                99.0 + index,
                1_000_000.0,
                100 + index,
                begin.strftime("%Y-%m-%d %H:%M:%S"),
                end.strftime("%Y-%m-%d %H:%M:%S"),
            ]
        )
    return rows


# -- MOEX ISS ---------------------------------------------------------------


def test_moex_parses_the_recorded_fixture() -> None:
    payload = load_fixture("moex_iss_SBER_1h.json")
    provider = MoexIssProvider(
        transport=transport(lambda request: httpx.Response(200, json=payload))
    )

    bars = provider.get_bars("SBER", Timeframe.H1, WINDOW_START, WINDOW_END)

    assert len(bars) == len(payload["candles"]["data"])
    assert bars[0].ts.tzinfo is not None
    # ISS returns Moscow time (UTC+3, no DST); the first fixture row must convert.
    first_begin = payload["candles"]["data"][0][6]
    expected = (
        datetime.fromisoformat(first_begin)
        .replace(tzinfo=timezone(timedelta(hours=3)))
        .astimezone(UTC)
    )
    assert bars[0].ts == expected
    assert bars[0].volume is not None
    assert provider.info.capabilities.delayed is False


def test_moex_requests_the_iss_interval_and_paginates() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        offset = int(request.url.params["start"])
        rows = (
            moex_rows(500) if offset == 0 else moex_rows(3, start=datetime(2026, 10, 21, 6, 0))  # noqa: DTZ001 - MSK wall clock
        )
        return httpx.Response(
            200,
            json={
                "candles": {
                    "columns": ["open", "close", "high", "low", "value", "volume", "begin", "end"],
                    "data": rows,
                }
            },
        )

    provider = MoexIssProvider(transport=transport(handler))
    bars = provider.get_bars("SBER", Timeframe.H1, WINDOW_START, WINDOW_END)

    assert len(bars) == 503
    assert len(requests) == 2
    assert requests[0].url.params["interval"] == "60"
    assert requests[0].url.params["start"] == "0"
    assert requests[1].url.params["start"] == "500"
    assert requests[0].url.params["from"] == "2026-10-01"


def test_moex_rejects_unsupported_timeframes_without_a_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("no request expected")

    provider = MoexIssProvider(transport=transport(handler))
    with pytest.raises(SymbolNotSupportedError, match="aggregate from 1m"):
        provider.get_bars("SBER", Timeframe.M5, WINDOW_START, WINDOW_END)


def test_moex_unknown_symbol_raises() -> None:
    provider = MoexIssProvider(transport=transport(lambda request: httpx.Response(404, json={})))
    with pytest.raises(SymbolNotSupportedError):
        provider.get_bars("NOPE", Timeframe.H1, WINDOW_START, WINDOW_END)


def test_moex_server_error_becomes_unavailable() -> None:
    provider = MoexIssProvider(
        max_retries=0, transport=transport(lambda request: httpx.Response(503, json={}))
    )
    with pytest.raises(ProviderUnavailableError):
        provider.get_bars("SBER", Timeframe.H1, WINDOW_START, WINDOW_END)


# -- Yahoo ------------------------------------------------------------------


def test_yahoo_parses_the_recorded_fixture() -> None:
    payload = load_fixture("yahoo_AAPL_1h.json")
    provider = YahooProvider(transport=transport(lambda request: httpx.Response(200, json=payload)))

    bars = provider.get_bars("AAPL", Timeframe.H1, WINDOW_START, WINDOW_END)

    result = payload["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    complete = [
        index
        for index in range(len(result["timestamp"]))
        if all(quote[key][index] is not None for key in ("open", "high", "low", "close"))
    ]
    assert len(bars) == len(complete)
    assert all(bar.ts.tzinfo is not None for bar in bars)
    assert bars[0].volume is not None
    assert provider.info.capabilities.delayed is True


def test_yahoo_forex_has_no_volume() -> None:
    payload = load_fixture("yahoo_EURUSD_X_1h.json")
    provider = YahooProvider(transport=transport(lambda request: httpx.Response(200, json=payload)))

    bars = provider.get_bars("EURUSD=X", Timeframe.H1, WINDOW_START, WINDOW_END)

    assert bars
    assert all(bar.volume is None for bar in bars), "FR-2: missing volume is None, never zero"


def test_yahoo_skips_rows_without_close() -> None:
    payload = load_fixture("yahoo_AAPL_1h.json")
    result = payload["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    complete_before = sum(
        1
        for index in range(len(result["timestamp"]))
        if all(quote[key][index] is not None for key in ("open", "high", "low", "close"))
    )
    quote["close"][0] = None
    provider = YahooProvider(transport=transport(lambda request: httpx.Response(200, json=payload)))

    bars = provider.get_bars("AAPL", Timeframe.H1, WINDOW_START, WINDOW_END)

    assert len(bars) == complete_before - 1


def test_yahoo_error_payload_is_reported() -> None:
    payload = {"chart": {"result": None, "error": {"code": "Not Found", "description": "No data"}}}
    provider = YahooProvider(transport=transport(lambda request: httpx.Response(200, json=payload)))
    with pytest.raises(SymbolNotSupportedError, match="Yahoo error"):
        provider.get_bars("NOPE", Timeframe.H1, WINDOW_START, WINDOW_END)


def test_yahoo_sends_the_expected_parameters() -> None:
    requests: list[httpx.Request] = []
    payload = load_fixture("yahoo_AAPL_1h.json")

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    provider = YahooProvider(transport=transport(handler))
    provider.get_bars("AAPL", Timeframe.H1, WINDOW_START, WINDOW_END)

    params = requests[0].url.params
    assert params["interval"] == "1h"
    assert params["includePrePost"] == "false"
    assert params["includeAdjustedClose"] == "false"
    assert int(params["period1"]) == int(WINDOW_START.timestamp())


# -- Binance ----------------------------------------------------------------


def test_binance_parses_the_recorded_fixture() -> None:
    payload = load_fixture("binance_BTCUSDT_1h.json")
    provider = BinanceProvider(
        transport=transport(lambda request: httpx.Response(200, json=payload))
    )

    bars = provider.get_bars("BTCUSDT", Timeframe.H1, WINDOW_START, WINDOW_END)

    assert len(bars) == len(payload)
    assert bars[0].ts == datetime.fromtimestamp(payload[0][0] / 1000, tz=UTC)
    assert bars[0].open == float(payload[0][1])
    assert provider.info.capabilities.realtime is True


def test_binance_uppercases_the_symbol_and_maps_the_interval() -> None:
    requests: list[httpx.Request] = []
    payload = load_fixture("binance_BTCUSDT_1h.json")

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    provider = BinanceProvider(transport=transport(handler))
    provider.get_bars("btcusdt", Timeframe.H4, WINDOW_START, WINDOW_END)

    assert requests[0].url.params["symbol"] == "BTCUSDT"
    assert requests[0].url.params["interval"] == "4h"
    assert requests[0].url.params["limit"] == "1000"


def test_binance_bad_symbol_is_not_supported() -> None:
    provider = BinanceProvider(
        max_retries=0, transport=transport(lambda request: httpx.Response(400, json={}))
    )
    with pytest.raises(SymbolNotSupportedError):
        provider.get_bars("NOPE", Timeframe.H1, WINDOW_START, WINDOW_END)


# -- MT5 bridge client ------------------------------------------------------


def test_mt5_client_reads_bars_through_the_bridge() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"terminal_available": True, "detail": "ok"})
        return httpx.Response(
            200,
            json={
                "bars": [
                    {
                        "ts": "2026-10-01T03:00:00+00:00",
                        "open": 1.1,
                        "high": 1.2,
                        "low": 1.0,
                        "close": 1.15,
                        "volume": 42.0,
                        "is_closed": True,
                    }
                ]
            },
        )

    provider = Mt5BridgeProvider(transport=transport(handler))
    bars = provider.get_bars("EURUSD", Timeframe.H1, WINDOW_START, WINDOW_END)

    assert len(bars) == 1
    assert bars[0].close == pytest.approx(1.15)
    assert bars[0].ts == datetime(2026, 10, 1, 3, 0, tzinfo=UTC)


def test_mt5_client_applies_broker_symbol_suffix() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"terminal_available": True, "detail": "ok"})
        seen.append(request.url.params["symbol"])
        return httpx.Response(200, json={"bars": []})

    provider = Mt5BridgeProvider(transport=transport(handler), symbol_suffix="rfd")
    provider.get_bars("USDCAD", Timeframe.H1, WINDOW_START, WINDOW_END)
    provider.get_bars("USDCADrfd", Timeframe.H1, WINDOW_START, WINDOW_END)
    assert seen == ["USDCADrfd", "USDCADrfd"]


def test_mt5_client_reports_an_unavailable_terminal() -> None:
    provider = Mt5BridgeProvider(
        transport=transport(
            lambda request: httpx.Response(
                200, json={"terminal_available": False, "detail": "terminal is not running"}
            )
        )
    )
    with pytest.raises(ProviderUnavailableError, match="terminal is not running"):
        provider.get_bars("EURUSD", Timeframe.H1, WINDOW_START, WINDOW_END)


def test_mt5_client_reports_a_dead_bridge() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = Mt5BridgeProvider(transport=transport(handler))
    available, detail = provider.health()
    assert available is False
    assert detail
