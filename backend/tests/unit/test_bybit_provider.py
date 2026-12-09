from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.data.providers.bybit import BybitProvider
from app.models.market import Timeframe


def test_bybit_klines_are_parsed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "retCode": 0,
                "result": {
                    "list": [
                        ["1767225600000", "100.0", "101.0", "99.0", "100.5", "10.0"],
                        ["1767222000000", "99.5", "100.5", "99.0", "100.0", "8.0"],
                    ]
                },
            },
        )

    provider = BybitProvider(transport=httpx.MockTransport(handler))
    bars = provider.get_bars(
        "BTCUSDT",
        Timeframe.H1,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 2, tzinfo=UTC),
    )
    assert len(bars) == 2
    assert bars[0].ts < bars[1].ts
    assert bars[0].close == 100.0
    assert bars[0].volume == 8.0
