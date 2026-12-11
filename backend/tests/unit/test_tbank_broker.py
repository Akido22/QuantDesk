from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import httpx
import pytest
from brokers.tbank import TbankBroker, TbankCredentials

from engine.execution import BrokerAuthError, BrokerError, OrderIntent, OrderType

ACCOUNT = "acc-1"
CREDS = TbankCredentials(token="tok", sandbox=True, verify_tls=False)


def make_broker(
    handler: Callable[[httpx.Request], httpx.Response],
    credentials: TbankCredentials = CREDS,
) -> tuple[TbankBroker, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = httpx.Client(
        base_url="https://sandbox-invest-public-api.tinkoff.ru",
        transport=httpx.MockTransport(wrapped),
    )
    return TbankBroker(credentials, client=client), requests


def route(request: httpx.Request) -> str:
    return request.url.path.rsplit("/", 1)[-1]


def test_health_requires_an_account() -> None:
    broker, requests = make_broker(lambda _request: httpx.Response(200, json={"accounts": []}))

    assert broker.health() is False
    assert [route(request) for request in requests] == ["GetSandboxAccounts"]


def test_health_checks_configured_account() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accounts": [{"id": ACCOUNT}]})

    matching = TbankCredentials(token="tok", sandbox=True, verify_tls=False, account_id=ACCOUNT)
    broker, _ = make_broker(handler, matching)
    assert broker.health() is True

    stale = TbankCredentials(token="tok", sandbox=True, verify_tls=False, account_id="acc-2")
    broker, _ = make_broker(handler, stale)
    assert broker.health() is False


def test_health_is_false_when_the_api_is_unavailable() -> None:
    broker, _ = make_broker(lambda _request: httpx.Response(503, json={}))

    assert broker.health() is False


def test_balance_and_positions() -> None:
    portfolio = {
        "totalAmountPortfolio": {"currency": "rub", "units": "1000", "nano": 0},
        "positions": [
            {"instrumentType": "currency", "quantity": {"units": "1000", "nano": 0}},
            {
                "instrumentType": "share",
                "ticker": "SBER",
                "quantity": {"units": "10", "nano": 0},
                "averagePositionPrice": {"units": "250", "nano": 0},
                "currentPrice": {"units": "280", "nano": 0},
                "expectedYield": {"units": "300", "nano": 0},
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if route(request) == "GetSandboxAccounts":
            return httpx.Response(200, json={"accounts": [{"id": ACCOUNT}]})
        return httpx.Response(200, json=portfolio)

    broker, requests = make_broker(handler)
    balance = broker.get_balance()
    assert balance.cash == pytest.approx(1000)
    assert balance.equity == pytest.approx(1000)
    positions = broker.get_positions()
    assert len(positions) == 1
    assert positions[0].symbol == "SBER"
    assert positions[0].qty == pytest.approx(10)
    assert requests[0].headers["Authorization"] == "Bearer tok"


def test_price_resolves_instrument_then_last_price() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        name = route(request)
        if name == "GetSandboxAccounts":
            return httpx.Response(200, json={"accounts": [{"id": ACCOUNT}]})
        if name == "ShareBy":
            return httpx.Response(200, json={"instrument": {"uid": "uid-sber", "lot": 1}})
        return httpx.Response(
            200,
            json={
                "lastPrices": [
                    {"instrumentUid": "uid-sber", "price": {"units": "283", "nano": 140000000}}
                ]
            },
        )

    broker, _ = make_broker(handler)
    assert broker.get_price("SBER") == pytest.approx(283.14)


def test_place_order_uses_lots_and_deterministic_uuid() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        name = route(request)
        if name == "GetSandboxAccounts":
            return httpx.Response(200, json={"accounts": [{"id": ACCOUNT}]})
        if name == "ShareBy":
            return httpx.Response(200, json={"instrument": {"uid": "uid-sber", "lot": 10}})
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "orderId": "broker-1",
                "executionReportStatus": "EXECUTION_REPORT_STATUS_NEW",
                "lotsRequested": "2",
                "lotsExecuted": "0",
            },
        )

    broker, _ = make_broker(handler)
    order = broker.place_order(
        OrderIntent(
            client_order_id="qd-abc",
            symbol="SBER",
            side="buy",
            qty=20,
            order_type=OrderType.LIMIT,
            price=250.5,
        )
    )
    assert order.order_id == "broker-1"
    assert order.qty == pytest.approx(20)
    assert order.status == "submitted"
    assert captured["quantity"] == "2"
    assert captured["direction"] == "ORDER_DIRECTION_BUY"
    assert captured["price"] == {"units": "250", "nano": 500000000}
    assert captured["orderId"] == str(uuid5(NAMESPACE_URL, "quantdesk:qd-abc"))


def test_cancel_and_get_order_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        name = route(request)
        if name == "GetSandboxAccounts":
            return httpx.Response(200, json={"accounts": [{"id": ACCOUNT}]})
        if name == "ShareBy":
            return httpx.Response(200, json={"instrument": {"uid": "uid-sber", "lot": 1}})
        if name == "GetSandboxOrderState":
            return httpx.Response(
                200,
                json={
                    "orderId": "broker-1",
                    "executionReportStatus": "EXECUTION_REPORT_STATUS_FILL",
                    "lotsRequested": "1",
                    "lotsExecuted": "1",
                    "executedOrderPrice": {"units": "250", "nano": 0},
                },
            )
        return httpx.Response(200, json={})

    broker, requests = make_broker(handler)
    assert broker.cancel_order(symbol="SBER", client_order_id="qd-abc") is True
    order = broker.get_order(symbol="SBER", client_order_id="qd-abc")
    assert order is not None
    assert order.status == "filled"
    assert order.filled_qty == pytest.approx(1)
    assert any(route(request) == "CancelSandboxOrder" for request in requests)


def test_auth_error_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": 16, "message": "unauthenticated"})

    broker, _ = make_broker(handler)
    with pytest.raises(BrokerAuthError):
        broker.get_balance()


def test_missing_instrument_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        name = route(request)
        if name == "GetSandboxAccounts":
            return httpx.Response(200, json={"accounts": [{"id": ACCOUNT}]})
        return httpx.Response(404, json={"code": 5, "message": "not found"})

    broker, _ = make_broker(handler)
    with pytest.raises(BrokerError):
        broker.get_price("NOPE")
