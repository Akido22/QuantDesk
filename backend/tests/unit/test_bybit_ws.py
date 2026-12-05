from __future__ import annotations

import hashlib
import hmac
from typing import Any

from brokers.bybit_ws import (
    MAINNET_WS,
    TESTNET_WS,
    BybitPrivateStream,
    BybitStreamCredentials,
)

CREDS = BybitStreamCredentials(api_key="key", api_secret="secret", testnet=True)


def test_auth_signature_matches_bybit_scheme() -> None:
    stream = BybitPrivateStream(CREDS)
    message = stream.auth_message(expires_ms=1700000000000)
    expected = hmac.new(b"secret", b"GET/realtime1700000000000", hashlib.sha256).hexdigest()
    assert message["op"] == "auth"
    assert message["args"] == ["key", 1700000000000, expected]


def test_subscribe_and_ping_messages() -> None:
    assert BybitPrivateStream.subscribe_message() == {
        "op": "subscribe",
        "args": ["order", "execution"],
    }
    assert BybitPrivateStream.ping_message() == {"op": "ping"}


def test_default_urls() -> None:
    assert BybitPrivateStream(CREDS)._url == TESTNET_WS
    assert (
        BybitPrivateStream(BybitStreamCredentials(api_key="k", api_secret="s", testnet=False))._url
        == MAINNET_WS
    )


def test_handle_message_dispatches_by_topic() -> None:
    orders: list[dict[str, Any]] = []
    executions: list[dict[str, Any]] = []
    stream = BybitPrivateStream(CREDS)
    stream._on_order = orders.append
    stream._on_execution = executions.append
    stream.handle_message({"topic": "order", "data": [{"orderLinkId": "a"}]})
    stream.handle_message({"topic": "execution", "data": [{"execId": "e1"}, {"execId": "e2"}]})
    stream.handle_message({"topic": "unknown", "data": [{"x": 1}]})
    stream.handle_message({"topic": "order", "data": "not-a-list"})
    assert orders == [{"orderLinkId": "a"}]
    assert executions == [{"execId": "e1"}, {"execId": "e2"}]


def test_handle_message_without_callbacks_is_safe() -> None:
    stream = BybitPrivateStream(CREDS)
    stream.handle_message({"topic": "order", "data": [{"x": 1}]})
    stream.handle_message({"topic": "execution", "data": [{"x": 1}]})
