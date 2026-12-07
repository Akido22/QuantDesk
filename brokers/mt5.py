"""MetaTrader 5 execution adapter (M7): HTTP client to `mt5_bridge`.

`qty` is in **lots** (MT5 volume). The bridge owns the terminal and the only
place where `MetaTrader5` is imported. Symbol decoration (broker suffix/prefix)
is applied here, never stored in the bridge.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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

_STATUS = {
    "submitted": "submitted",
    "open": "submitted",
    "partially_filled": "partially_filled",
    "filled": "filled",
    "canceled": "canceled",
    "rejected": "rejected",
    "expired": "expired",
}


@dataclass(frozen=True, slots=True)
class Mt5Credentials:
    base_url: str = "http://127.0.0.1:6600"
    symbol_prefix: str = ""
    symbol_suffix: str = ""
    timeout: float = 10.0
    #: Units per lot; FX majors are 100_000. Keeps risk notional meaningful.
    contract_size: float = 100_000.0


class Mt5Broker:
    name = "mt5"

    def __init__(
        self,
        credentials: Mt5Credentials,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._credentials = credentials
        self._client = client or httpx.Client(
            base_url=credentials.base_url, timeout=credentials.timeout
        )
        self._owns_client = client is None

    # -- public API ---------------------------------------------------------

    def health(self) -> bool:
        try:
            response = self._client.get("/healthz")
            response.raise_for_status()
            return bool(response.json().get("terminal_available"))
        except (httpx.HTTPError, ValueError):
            return False

    def get_balance(self) -> BrokerBalance:
        payload = self._json("GET", "/account")
        return BrokerBalance(
            currency=str(payload.get("currency") or "USD"),
            cash=float(payload.get("balance") or 0),
            equity=float(payload.get("equity") or 0),
            available=float(payload.get("margin_free") or 0),
        )

    def get_positions(self) -> list[BrokerPosition]:
        rows = self._request("GET", "/positions")
        return [
            BrokerPosition(
                symbol=str(row.get("symbol") or ""),
                qty=float(row.get("volume") or 0) * self._credentials.contract_size,
                avg_price=float(row.get("price_open") or 0),
                unrealized_pnl=float(row.get("profit") or 0),
                side=str(row.get("side") or "buy"),
                mark_price=float(row.get("price_open") or 0),
                position_id=str(row.get("ticket") or ""),
            )
            for row in rows
        ]

    def close_position(self, position: BrokerPosition) -> bool:
        if not position.position_id:
            raise BrokerError("MT5 close requires a position ticket")
        result = self._json(
            "POST",
            "/close",
            json={"ticket": int(position.position_id)},
        )
        return bool(result.get("closed"))

    def get_price(self, symbol: str) -> float:
        payload = self._json("GET", "/quote", params={"symbol": self._resolve(symbol)})
        bid = float(payload.get("bid") or 0)
        ask = float(payload.get("ask") or 0)
        if bid <= 0 or ask <= 0:
            raise BrokerError(f"no MT5 quote for {symbol}")
        return (bid + ask) / 2

    def place_order(self, intent: OrderIntent) -> BrokerOrder:
        if intent.order_type is OrderType.LIMIT and intent.price is None:
            raise BrokerError("limit order requires price")
        payload = {
            "symbol": self._resolve(intent.symbol),
            "side": intent.side.lower(),
            "volume": intent.qty / self._credentials.contract_size,
            "order_type": "limit" if intent.order_type is OrderType.LIMIT else "market",
            "price": intent.price,
            "client_order_id": intent.client_order_id,
        }
        result = self._json("POST", "/order", json=payload)
        status = _STATUS.get(str(result.get("status") or ""), "rejected")
        if status == "rejected":
            raise BrokerError(
                f"MT5 rejected order retcode={result.get('retcode')}",
                code=int(result.get("retcode") or 0),
            )
        return BrokerOrder(
            order_id=str(result.get("ticket") or ""),
            client_order_id=intent.client_order_id,
            symbol=intent.symbol,
            side=intent.side.lower(),
            qty=float(result.get("volume") or 0) * self._credentials.contract_size
            if result.get("volume")
            else intent.qty,
            filled_qty=0.0,
            avg_price=float(result.get("price") or intent.price or 0),
            status=status,
        )

    def cancel_order(
        self,
        *,
        symbol: str,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> bool:
        ticket = order_id
        if ticket is None and client_order_id is not None:
            found = self.get_order(symbol=symbol, client_order_id=client_order_id)
            ticket = None if found is None else found.order_id
        if ticket is None:
            raise BrokerError("order_id or client_order_id is required")
        result = self._json("DELETE", "/order", params={"ticket": ticket})
        return bool(result.get("cancelled"))

    def get_order(
        self,
        *,
        symbol: str,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> BrokerOrder | None:
        params: dict[str, Any] = {}
        if order_id is not None:
            params["ticket"] = order_id
        elif client_order_id is not None:
            params["comment"] = client_order_id
        else:
            raise BrokerError("order_id or client_order_id is required")
        try:
            row = self._json("GET", "/order", params=params)
        except _NotFoundError:
            return None
        return self._to_order(row, symbol)

    def get_open_orders(self) -> list[BrokerOrder]:
        rows = self._request("GET", "/orders")
        return [self._to_order(row, str(row.get("symbol") or "")) for row in rows]

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # -- internals ----------------------------------------------------------

    def _resolve(self, symbol: str) -> str:
        resolved = symbol
        if self._credentials.symbol_prefix and not resolved.startswith(
            self._credentials.symbol_prefix
        ):
            resolved = self._credentials.symbol_prefix + resolved
        if self._credentials.symbol_suffix and not resolved.endswith(
            self._credentials.symbol_suffix
        ):
            resolved = resolved + self._credentials.symbol_suffix
        return resolved

    def _to_order(self, row: dict[str, Any], symbol: str) -> BrokerOrder:
        comment = str(row.get("comment") or "")
        return BrokerOrder(
            order_id=str(row.get("ticket") or ""),
            client_order_id=comment,
            symbol=symbol or str(row.get("symbol") or ""),
            side="buy",
            qty=float(row.get("volume") or 0) * self._credentials.contract_size,
            filled_qty=float(row.get("filled_volume") or 0) * self._credentials.contract_size,
            avg_price=float(row.get("price") or 0),
            status=_STATUS.get(str(row.get("state") or ""), "submitted"),
            raw=row,
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise BrokerUnavailableError(f"mt5_bridge transport error: {exc}") from exc
        if response.status_code == 404:
            raise _NotFoundError(response.text)
        if response.status_code >= 500:
            raise BrokerUnavailableError(f"mt5_bridge HTTP {response.status_code}")
        if response.status_code == 401:
            raise BrokerAuthError("mt5_bridge rejected the request")
        if response.status_code >= 400:
            raise BrokerError(f"mt5_bridge HTTP {response.status_code}: {response.text[:200]}")
        try:
            return response.json()
        except ValueError as exc:
            raise BrokerError("mt5_bridge returned non-JSON") from exc

    def _json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        payload = self._request(method, path, **kwargs)
        if not isinstance(payload, dict):
            raise BrokerError("mt5_bridge returned an unexpected payload")
        return payload


class _NotFoundError(BrokerError):
    pass


__all__ = ["Mt5Broker", "Mt5Credentials"]
