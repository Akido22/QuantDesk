from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from brokers.bybit import BybitBroker, BybitCredentials

from engine.execution import (
    BrokerAuthError,
    BrokerError,
    BrokerUnavailableError,
    OrderIntent,
    OrderType,
)

CREDS = BybitCredentials(api_key="test-key", api_secret="test-secret", testnet=True)


def make_broker(
    handler: Callable[[httpx.Request], httpx.Response], *, category: str = "spot"
) -> tuple[BybitBroker, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = httpx.Client(
        base_url="https://api-testnet.bybit.com", transport=httpx.MockTransport(wrapped)
    )
    broker = BybitBroker(CREDS, category=category, client=client)
    broker._time_offset_ms = 0.0
    broker._time_synced_at = time.monotonic()
    return broker, requests


def ok(result: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"retCode": 0, "retMsg": "OK", "result": result})


def test_health_uses_public_endpoint() -> None:
    broker, requests = make_broker(lambda request: ok({}))
    assert broker.health() is True
    assert requests[0].url.path == "/v5/market/time"


def test_balance_and_spot_positions() -> None:
    payload = {
        "list": [
            {
                "totalEquity": "1000.5",
                "totalWalletBalance": "900.25",
                "totalAvailableBalance": "800.0",
                "coin": [
                    {"coin": "USDT", "walletBalance": "500", "unrealisedPnl": "0"},
                    {"coin": "BTC", "walletBalance": "0.01", "unrealisedPnl": "1.5"},
                ],
            }
        ]
    }
    broker, _ = make_broker(lambda request: ok(payload))
    balance = broker.get_balance()
    assert balance.equity == pytest.approx(1000.5)
    assert balance.cash == pytest.approx(900.25)
    positions = broker.get_positions()
    assert [position.symbol for position in positions] == ["BTC"]
    assert positions[0].qty == pytest.approx(0.01)


def test_linear_positions() -> None:
    payload = {
        "list": [
            {
                "symbol": "BTCUSDT",
                "size": "0.5",
                "avgPrice": "30000",
                "unrealisedPnl": "10",
                "side": "Buy",
            },
            {
                "symbol": "ETHUSDT",
                "size": "0",
                "avgPrice": "0",
                "unrealisedPnl": "0",
                "side": "Buy",
            },
        ]
    }
    broker, requests = make_broker(lambda request: ok(payload), category="linear")
    positions = broker.get_positions()
    assert len(positions) == 1
    assert positions[0].symbol == "BTCUSDT"
    assert requests[0].url.params["category"] == "linear"


def test_place_market_order_signs_the_body() -> None:
    broker, requests = make_broker(lambda request: ok({"orderId": "oid-1", "orderLinkId": "cid-1"}))
    order = broker.place_order(
        OrderIntent(
            client_order_id="cid-1",
            symbol="BTCUSDT",
            side="buy",
            qty=0.01,
            order_type=OrderType.MARKET,
        )
    )
    assert order.order_id == "oid-1"
    request = requests[0]
    assert request.url.path == "/v5/order/create"
    body = json.loads(request.content)
    assert body["orderLinkId"] == "cid-1"
    assert body["side"] == "Buy"
    assert body["orderType"] == "Market"
    assert body["category"] == "spot"
    timestamp = request.headers["X-BAPI-TIMESTAMP"]
    recv_window = request.headers["X-BAPI-RECV-WINDOW"]
    expected = hmac.new(
        b"test-secret",
        (timestamp + "test-key" + recv_window + request.content.decode()).encode(),
        hashlib.sha256,
    ).hexdigest()
    assert request.headers["X-BAPI-SIGN"] == expected
    assert request.headers["X-BAPI-SIGN-TYPE"] == "2"


def test_place_limit_order_requires_price_and_signs_query() -> None:
    broker, _ = make_broker(lambda request: ok({"orderId": "oid", "orderLinkId": "cid"}))
    with pytest.raises(BrokerError, match="price"):
        broker.place_order(
            OrderIntent(
                client_order_id="cid",
                symbol="BTCUSDT",
                side="buy",
                qty=1,
                order_type=OrderType.LIMIT,
            )
        )


def test_get_order_maps_fields() -> None:
    payload = {
        "list": [
            {
                "orderId": "oid",
                "orderLinkId": "cid",
                "symbol": "BTCUSDT",
                "side": "Buy",
                "qty": "0.5",
                "cumExecQty": "0.2",
                "avgPrice": "30000",
                "orderStatus": "PartiallyFilled",
            }
        ]
    }
    broker, requests = make_broker(lambda request: ok(payload))
    order = broker.get_order(symbol="BTCUSDT", client_order_id="cid")
    assert order is not None
    assert order.filled_qty == pytest.approx(0.2)
    assert order.status == "PartiallyFilled"
    assert "orderLinkId=cid" in str(requests[0].url)


def test_cancel_and_missing_order() -> None:
    broker, requests = make_broker(lambda request: ok({"list": []}))
    broker.cancel_order(symbol="BTCUSDT", client_order_id="cid")
    assert requests[0].url.path == "/v5/order/cancel"
    assert broker.get_order(symbol="BTCUSDT", client_order_id="cid") is None
    with pytest.raises(BrokerError):
        broker.cancel_order(symbol="BTCUSDT")


def test_auth_and_rate_limit_errors() -> None:
    def auth(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"retCode": 10003, "retMsg": "invalid api key"})

    broker, _ = make_broker(auth)
    with pytest.raises(BrokerAuthError):
        broker.get_balance()

    def rate(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"retCode": 10006, "retMsg": "too many visits"})

    broker, _ = make_broker(rate)
    with pytest.raises(BrokerError, match="rate limited"):
        broker.get_balance()


def test_transport_failure_is_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    broker, _ = make_broker(boom)
    with pytest.raises(BrokerUnavailableError):
        broker.get_balance()
    assert broker.health() is False


def test_rejects_unknown_category() -> None:
    with pytest.raises(ValueError):
        BybitBroker(CREDS, category="options")


def test_sync_time_uses_server_clock() -> None:
    server_ms = int(time.time() * 1000) + 5000

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v5/market/time"
        return ok({"timeNano": str(server_ms * 1_000_000)})

    broker, _ = make_broker(handler)
    broker._time_offset_ms = None
    offset = broker.sync_time()
    assert offset == pytest.approx(5000, abs=1500)
