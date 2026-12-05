from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.data.providers.tbank import TbankProvider
from app.models.market import Timeframe


def _quotation(value: float) -> dict[str, object]:
    units = int(value)
    nano = round((value - units) * 1_000_000_000)
    return {"units": str(units), "nano": nano}


def test_candles_are_parsed_and_ticker_resolved() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("InstrumentsService/Shares"):
            return httpx.Response(
                200,
                json={
                    "instruments": [
                        {"ticker": "SBER", "figi": "BBG004730N88", "classCode": "TQBR"},
                        {"ticker": "GAZP", "figi": "BBG004730RP0", "classCode": "TQBR"},
                    ]
                },
            )
        body = __import__("json").loads(request.content)
        seen.append(body)
        return httpx.Response(
            200,
            json={
                "candles": [
                    {
                        "time": "2026-12-01T07:00:00Z",
                        "open": _quotation(100.5),
                        "high": _quotation(101.0),
                        "low": _quotation(99.5),
                        "close": _quotation(100.8),
                        "volume": "12345",
                        "isComplete": True,
                    },
                    {
                        "time": "2026-12-01T08:00:00Z",
                        "open": _quotation(100.8),
                        "high": _quotation(102.0),
                        "low": _quotation(100.0),
                        "close": _quotation(101.9),
                        "volume": "999",
                        "isComplete": True,
                    },
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    provider = TbankProvider("token", transport=transport)
    bars = provider.get_bars(
        "SBER",
        Timeframe.H1,
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2026, 12, 2, tzinfo=UTC),
    )
    assert len(bars) == 2
    assert bars[0].open == 100.5
    assert bars[0].close == 100.8
    assert bars[0].volume == 12345.0
    assert bars[0].is_closed is True
    assert seen[0]["figi"] == "BBG004730N88"
    assert seen[0]["interval"] == "CANDLE_INTERVAL_HOUR"
