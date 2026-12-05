"""Constants and test doubles shared by fixtures and tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.data.providers.base import ProviderInfo
from app.models.market import Bar, ProviderCapabilities, RawBar, Timeframe

TEST_SECRET_KEY = "test-secret-key-that-is-long-enough-32-plus"
TEST_ADMIN_EMAIL = "admin@quantdesk.test"
TEST_ADMIN_PASSWORD = "test-admin-password"

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "providers"


def login(
    client: TestClient, *, email: str = TEST_ADMIN_EMAIL, password: str = TEST_ADMIN_PASSWORD
) -> dict[str, str]:
    """Log in and return an Authorization header."""
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def make_bars(
    instrument_id: int,
    *,
    start: datetime | None = None,
    count: int = 120,
    timeframe: Timeframe = Timeframe.H1,
    first_price: float = 100.0,
    step: float = 0.5,
    volume: float | None = 1000.0,
) -> list[Bar]:
    origin = start or datetime(2026, 1, 1, tzinfo=UTC)
    bars: list[Bar] = []
    for index in range(count):
        price = first_price + step * index
        bars.append(
            Bar(
                instrument_id=instrument_id,
                ts=origin + timedelta(seconds=timeframe.seconds * index),
                open=price,
                high=price + 1.0,
                low=price - 1.0,
                close=price + 0.5,
                volume=volume,
                is_closed=True,
            )
        )
    return bars


def to_raw(bars: list[Bar]) -> list[RawBar]:
    return [
        RawBar(
            ts=bar.ts,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            is_closed=bar.is_closed,
        )
        for bar in bars
    ]


class FakeProvider:
    """A `MarketDataProvider` that returns canned bars and never touches the network."""

    def __init__(
        self,
        provider_id: str,
        bars: list[RawBar],
        *,
        capabilities: ProviderCapabilities | None = None,
        error: Exception | None = None,
        delayed: bool = False,
    ) -> None:
        self._bars = bars
        self._error = error
        self.info = ProviderInfo(
            id=provider_id,
            kind="market_data",
            capabilities=capabilities
            or ProviderCapabilities(
                timeframes=(Timeframe.H1, Timeframe.D1, Timeframe.M1, Timeframe.M5),
                delayed=delayed,
            ),
        )
        self.calls: list[tuple[str, Timeframe, datetime, datetime]] = []

    def get_bars(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
        *,
        limit: int | None = None,
    ) -> list[RawBar]:
        self.calls.append((symbol, timeframe, start, end))
        if self._error is not None:
            raise self._error
        selected = [bar for bar in self._bars if start <= bar.ts <= end]
        return selected[-limit:] if limit is not None else selected

    def health(self) -> tuple[bool, str]:
        return self._error is None, "fake"
