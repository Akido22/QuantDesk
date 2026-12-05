"""Bybit v5 spot/linear adapter (SPEC FR-8, ADR-010).

Only REST is implemented in M6 core; the websocket order stream comes later.
Signing follows the documented v5 scheme:

    payload = timestamp + api_key + recv_window + (query_string | json_body)
    sign    = HMAC_SHA256(api_secret, payload)

Nothing here logs secrets; errors carry the exchange retCode and message.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from engine.execution import (
    BrokerAuthError,
    BrokerBalance,
    BrokerError,
    BrokerOrder,
    BrokerPosition,
    BrokerUnavailableError,
    OrderIntent,
    OrderType,
)

TESTNET_URL = "https://api-testnet.bybit.com"
MAINNET_URL = "https://api.bybit.com"

_AUTH_CODES = {10003, 10004, 33004, 10005}
_RATE_CODES = {10006, 10018}


@dataclass(frozen=True, slots=True)
class BybitCredentials:
    api_key: str
    api_secret: str
    testnet: bool = True
    recv_window_ms: int = 5000


class BybitBroker:
    name = "bybit"

    def __init__(
        self,
        credentials: BybitCredentials,
        *,
        category: str = "spot",
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        if category not in {"spot", "linear"}:
            msg = f"unsupported Bybit category {category!r}"
            raise ValueError(msg)
        self._credentials = credentials
        self._category = category
        self._base_url = TESTNET_URL if credentials.testnet else MAINNET_URL
        self._client = client or httpx.Client(base_url=self._base_url, timeout=timeout)
        self._owns_client = client is None
        self._time_offset_ms: float | None = None
        self._time_synced_at = 0.0

    # -- public API ---------------------------------------------------------

    def health(self) -> bool:
        try:
            self._request("GET", "/v5/market/time", public=True)
        except BrokerError:
            return False
        return True

    def sync_time(self) -> float:
        """Bybit rejects requests whose timestamp drifts too far; align with its clock."""
        response = self._client.request("GET", "/v5/market/time")
        payload = _unwrap(response)
        nano = payload.get("timeNano")
        if nano is not None:
            server_ms = int(str(nano)) / 1_000_000.0
        else:
            server_ms = float(payload.get("timeSecond") or 0) * 1000.0
        if server_ms <= 0:
            raise BrokerError("Bybit did not return server time")
        self._time_offset_ms = server_ms - time.time() * 1000.0
        self._time_synced_at = time.monotonic()
        return self._time_offset_ms

    def _timestamp_ms(self) -> int:
        if self._time_offset_ms is None or time.monotonic() - self._time_synced_at > 300:
            try:
                self.sync_time()
            except BrokerError:
                self._time_offset_ms = 0.0
                self._time_synced_at = time.monotonic()
        offset = self._time_offset_ms or 0.0
        return int(time.time() * 1000.0 + offset)

    def get_balance(self) -> BrokerBalance:
        result = self._request(
            "GET", "/v5/account/wallet-balance", params={"accountType": "UNIFIED"}
        )
        accounts = result.get("list") or []
        if not accounts:
            return BrokerBalance(currency="USD", cash=0.0, equity=0.0, available=0.0)
        account = accounts[0]
        return BrokerBalance(
            currency="USD",
            cash=_float(account.get("totalWalletBalance")),
            equity=_float(account.get("totalEquity")),
            available=_float(account.get("totalAvailableBalance")),
        )

    def get_positions(self) -> list[BrokerPosition]:
        if self._category == "linear":
            return self._linear_positions()
        return self._spot_positions()

    def place_order(self, intent: OrderIntent) -> BrokerOrder:
        body: dict[str, Any] = {
            "category": intent.category or self._category,
            "symbol": intent.symbol,
            "side": "Buy" if intent.side.lower() == "buy" else "Sell",
            "orderType": "Market" if intent.order_type is OrderType.MARKET else "Limit",
            "qty": _num(intent.qty),
            "orderLinkId": intent.client_order_id,
        }
        if intent.order_type is OrderType.LIMIT:
            if intent.price is None:
                raise BrokerError("limit order requires price")
            body["price"] = _num(intent.price)
            body["timeInForce"] = "GTC"
        else:
            body["timeInForce"] = "IOC"
        if intent.reduce_only:
            body["reduceOnly"] = True
        result = self._request("POST", "/v5/order/create", body=body)
        order_id = str(result.get("orderId") or "")
        if not order_id:
            raise BrokerError("Bybit did not return orderId")
        return BrokerOrder(
            order_id=order_id,
            client_order_id=str(result.get("orderLinkId") or intent.client_order_id),
            symbol=intent.symbol,
            side=intent.side.lower(),
            qty=intent.qty,
            filled_qty=0.0,
            avg_price=None,
            status="submitted",
        )

    def cancel_order(
        self,
        *,
        symbol: str,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> bool:
        if order_id is None and client_order_id is None:
            raise BrokerError("order_id or client_order_id is required")
        body: dict[str, Any] = {"category": self._category, "symbol": symbol}
        if order_id is not None:
            body["orderId"] = order_id
        if client_order_id is not None:
            body["orderLinkId"] = client_order_id
        self._request("POST", "/v5/order/cancel", body=body)
        return True

    def get_order(
        self,
        *,
        symbol: str,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> BrokerOrder | None:
        params: dict[str, Any] = {"category": self._category, "symbol": symbol}
        if order_id is not None:
            params["orderId"] = order_id
        elif client_order_id is not None:
            params["orderLinkId"] = client_order_id
        else:
            raise BrokerError("order_id or client_order_id is required")
        result = self._request("GET", "/v5/order/realtime", params=params)
        rows = result.get("list") or []
        if not rows:
            return None
        row = rows[0]
        return BrokerOrder(
            order_id=str(row.get("orderId") or ""),
            client_order_id=str(row.get("orderLinkId") or ""),
            symbol=str(row.get("symbol") or symbol),
            side=str(row.get("side") or "").lower(),
            qty=_float(row.get("qty")),
            filled_qty=_float(row.get("cumExecQty")),
            avg_price=_optional_float(row.get("avgPrice")),
            status=str(row.get("orderStatus") or "New"),
            raw=row,
        )

    def get_price(self, symbol: str) -> float:
        result = self._request(
            "GET",
            "/v5/market/tickers",
            params={"category": self._category, "symbol": symbol},
            public=True,
        )
        rows = result.get("list") or []
        if not rows:
            raise BrokerError(f"no ticker for {symbol}")
        price = _float(rows[0].get("lastPrice"))
        if price <= 0:
            raise BrokerError(f"invalid price for {symbol}")
        return price

    def get_open_orders(self) -> list[BrokerOrder]:
        result = self._request(
            "GET", "/v5/order/realtime", params={"category": self._category, "openOnly": 0}
        )
        rows = result.get("list") or []
        orders: list[BrokerOrder] = []
        for row in rows:
            orders.append(
                BrokerOrder(
                    order_id=str(row.get("orderId") or ""),
                    client_order_id=str(row.get("orderLinkId") or ""),
                    symbol=str(row.get("symbol") or ""),
                    side=str(row.get("side") or "").lower(),
                    qty=_float(row.get("qty")),
                    filled_qty=_float(row.get("cumExecQty")),
                    avg_price=_optional_float(row.get("avgPrice")),
                    status=str(row.get("orderStatus") or "New"),
                    raw=row,
                )
            )
        return orders

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # -- internals ----------------------------------------------------------

    def _linear_positions(self) -> list[BrokerPosition]:
        result = self._request(
            "GET", "/v5/position/list", params={"category": "linear", "settleCoin": "USDT"}
        )
        rows = result.get("list") or []
        positions: list[BrokerPosition] = []
        for row in rows:
            qty = _float(row.get("size"))
            if abs(qty) < 1e-12:
                continue
            positions.append(
                BrokerPosition(
                    symbol=str(row.get("symbol") or ""),
                    qty=qty,
                    avg_price=_float(row.get("avgPrice")),
                    unrealized_pnl=_float(row.get("unrealisedPnl")),
                    side=str(row.get("side") or "Buy").lower(),
                    mark_price=_float(row.get("markPrice")),
                )
            )
        return positions

    def _spot_positions(self) -> list[BrokerPosition]:
        result = self._request(
            "GET", "/v5/account/wallet-balance", params={"accountType": "UNIFIED"}
        )
        accounts = result.get("list") or []
        if not accounts:
            return []
        positions: list[BrokerPosition] = []
        stablecoins = {"USDT", "USDC", "USD"}
        for coin in accounts[0].get("coin") or []:
            name = str(coin.get("coin") or "").upper()
            qty = _float(coin.get("walletBalance"))
            if qty <= 0 or name in stablecoins:
                continue
            mark = _float(coin.get("usdValue")) / qty if qty > 0 else 0.0
            positions.append(
                BrokerPosition(
                    symbol=name,
                    qty=qty,
                    avg_price=mark,
                    unrealized_pnl=_float(coin.get("unrealisedPnl")),
                    side="buy",
                    mark_price=mark,
                )
            )
        return positions

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        public: bool = False,
    ) -> dict[str, Any]:
        if public:
            try:
                response = self._client.request(method, path, params=params)
            except httpx.HTTPError as exc:
                raise BrokerUnavailableError(f"Bybit transport error: {exc}") from exc
            return _unwrap(response)

        timestamp = str(self._timestamp_ms())
        recv_window = str(self._credentials.recv_window_ms)
        if method == "GET":
            query = urlencode(sorted((params or {}).items()))
            payload = timestamp + self._credentials.api_key + recv_window + query
            request_params: dict[str, Any] | None = params
            request_body = None
            if query:
                path = f"{path}?{query}"
                request_params = None
        else:
            body_text = json.dumps(body or {}, separators=(",", ":"))
            payload = timestamp + self._credentials.api_key + recv_window + body_text
            request_params = None
            request_body = body_text

        signature = hmac.new(
            self._credentials.api_secret.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        headers = {
            "X-BAPI-API-KEY": self._credentials.api_key,
            "X-BAPI-SIGN": signature,
            "X-BAPI-SIGN-TYPE": "2",
            "X-BAPI-TIMESTAMP": timestamp,
            "X-BAPI-RECV-WINDOW": recv_window,
            "Content-Type": "application/json",
        }
        try:
            response = self._client.request(
                method,
                path,
                params=request_params,
                content=request_body,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise BrokerUnavailableError(f"Bybit transport error: {exc}") from exc
        return _unwrap(response)


def _unwrap(response: httpx.Response) -> dict[str, Any]:
    if response.status_code >= 500:
        raise BrokerUnavailableError(f"Bybit HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise BrokerError(f"Bybit returned non-JSON (HTTP {response.status_code})") from exc
    code = payload.get("retCode")
    if code != 0:
        message = str(payload.get("retMsg") or "unknown Bybit error")
        if code in _AUTH_CODES:
            raise BrokerAuthError(message, code=int(code))
        if code in _RATE_CODES:
            raise BrokerError(f"rate limited: {message}", code=int(code))
        raise BrokerError(message, code=int(code) if isinstance(code, int) else None)
    result = payload.get("result")
    return result if isinstance(result, dict) else {}


def _num(value: float) -> str:
    text = f"{value:.10f}".rstrip("0").rstrip(".")
    return text or "0"


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


__all__ = ["MAINNET_URL", "TESTNET_URL", "BybitBroker", "BybitCredentials"]
