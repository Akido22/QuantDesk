from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from brokers.mt5 import Mt5Broker, Mt5Credentials

from engine.execution import BrokerError, BrokerPosition, OrderIntent, OrderType

CREDS = Mt5Credentials(symbol_suffix="rfd", contract_size=1.0)


def make_broker(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[Mt5Broker, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = httpx.Client(base_url="http://bridge", transport=httpx.MockTransport(wrapped))
    return Mt5Broker(CREDS, client=client), requests


def test_health_balance_positions_quote() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/healthz":
            return httpx.Response(200, json={"terminal_available": True})
        if path == "/account":
            return httpx.Response(
                200,
                json={"currency": "USD", "balance": 100000, "equity": 100100, "margin_free": 99000},
            )
        if path == "/positions":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "EURUSD",
                        "volume": 0.5,
                        "price_open": 1.08,
                        "profit": 12.5,
                        "side": "buy",
                    }
                ],
            )
        return httpx.Response(200, json={"bid": 1.081, "ask": 1.083})

    broker, requests = make_broker(handler)
    assert broker.health() is True
    balance = broker.get_balance()
    assert balance.cash == pytest.approx(100000)
    assert balance.equity == pytest.approx(100100)
    position = broker.get_positions()[0]
    assert position.symbol == "EURUSD"
    assert position.qty == pytest.approx(0.5)
    assert broker.get_price("EURUSD") == pytest.approx(1.082)
    assert requests[-1].url.params["symbol"] == "EURUSDrfd"


def test_place_limit_order_maps_status_and_suffix() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(__import__("json").loads(request.content))
        return httpx.Response(
            200,
            json={
                "ticket": 123,
                "status": "submitted",
                "price": 1.07,
                "volume": 0.1,
                "retcode": 10009,
            },
        )

    broker, _ = make_broker(handler)
    order = broker.place_order(
        OrderIntent(
            client_order_id="qd-1",
            symbol="EURUSD",
            side="buy",
            qty=0.1,
            order_type=OrderType.LIMIT,
            price=1.07,
        )
    )
    assert order.order_id == "123"
    assert order.status == "submitted"
    assert order.qty == pytest.approx(0.1)
    assert captured["symbol"] == "EURUSDrfd"
    assert captured["client_order_id"] == "qd-1"


def test_place_rejected_raises() -> None:
    broker, _ = make_broker(
        lambda request: httpx.Response(
            200, json={"ticket": 0, "status": "rejected", "retcode": 10030}
        )
    )
    with pytest.raises(BrokerError, match="rejected"):
        broker.place_order(OrderIntent(client_order_id="q", symbol="EURUSD", side="buy", qty=0.1))


def test_get_by_comment_cancel_and_missing() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.method == "DELETE":
            return httpx.Response(200, json={"cancelled": True})
        if request.url.params.get("comment") == "missing":
            return httpx.Response(404, json={"detail": "order not found"})
        return httpx.Response(
            200,
            json={
                "ticket": 7,
                "symbol": "EURUSD",
                "volume": 0.1,
                "filled_volume": 0,
                "price": 1.07,
                "state": "submitted",
                "comment": "qd-1",
            },
        )

    broker, _ = make_broker(handler)
    order = broker.get_order(symbol="EURUSD", client_order_id="qd-1")
    assert order is not None
    assert order.order_id == "7"
    assert order.client_order_id == "qd-1"
    assert broker.get_order(symbol="EURUSD", client_order_id="missing") is None
    assert broker.cancel_order(symbol="EURUSD", order_id="7") is True
    assert calls[0] == "/order"
    assert calls[-1] == "/order"


def test_contract_size_converts_lots_to_units() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/order":
            captured.update(__import__("json").loads(request.content))
            return httpx.Response(
                200,
                json={
                    "ticket": 1,
                    "status": "submitted",
                    "price": 1.08,
                    "volume": 0.5,
                    "retcode": 10009,
                },
            )
        return httpx.Response(200, json=[])

    client = httpx.Client(base_url="http://bridge", transport=httpx.MockTransport(handler))
    broker = Mt5Broker(Mt5Credentials(contract_size=100_000.0), client=client)
    order = broker.place_order(
        OrderIntent(client_order_id="q", symbol="EURUSD", side="buy", qty=50_000)
    )
    assert captured["volume"] == pytest.approx(0.5)
    assert order.qty == pytest.approx(50_000)


def test_close_position_sends_the_ticket() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/close":
            captured.update(__import__("json").loads(request.content))
            return httpx.Response(200, json={"closed": True, "retcode": 10009, "ticket": 777})
        return httpx.Response(404)

    client = httpx.Client(base_url="http://bridge", transport=httpx.MockTransport(handler))
    broker = Mt5Broker(Mt5Credentials(contract_size=1.0), client=client)
    position = BrokerPosition(
        symbol="EURUSD",
        qty=0.01,
        avg_price=1.08,
        side="buy",
        position_id="777",
    )
    assert broker.close_position(position) is True
    assert captured["ticket"] == 777
