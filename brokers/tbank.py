"""T-Bank Invest API adapter (M6.1, sandbox first).

REST facade of the gRPC Invest API: every call is POST
`<root>/tinkoff.public.invest.api.contract.v1.<Service>/<Method>` with a Bearer
token. Quantities in T-Bank are **lots**; this adapter converts to shares using
the instrument's `lot`, because the rest of QuantDesk speaks shares.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import NAMESPACE_URL, uuid5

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

SANDBOX_ROOT = "https://sandbox-invest-public-api.tinkoff.ru/rest"
PROD_ROOT = "https://invest-public-api.tinkoff.ru/rest"
API_PREFIX = "tinkoff.public.invest.api.contract.v1."

_STATUS_MAP = {
    "EXECUTION_REPORT_STATUS_NEW": "submitted",
    "EXECUTION_REPORT_STATUS_PARTIALLYFILL": "partially_filled",
    "EXECUTION_REPORT_STATUS_FILL": "filled",
    "EXECUTION_REPORT_STATUS_REJECTED": "rejected",
    "EXECUTION_REPORT_STATUS_CANCELLED": "canceled",
}


@dataclass(frozen=True, slots=True)
class TbankCredentials:
    token: str
    sandbox: bool = True
    verify_tls: bool = True
    timeout: float = 15.0
    account_id: str | None = None


class TbankBroker:
    name = "tbank"

    def __init__(
        self,
        credentials: TbankCredentials,
        *,
        client: httpx.Client | None = None,
        root: str | None = None,
    ) -> None:
        self._credentials = credentials
        self._root = root or (SANDBOX_ROOT if credentials.sandbox else PROD_ROOT)
        self._client = client or httpx.Client(
            timeout=credentials.timeout, verify=credentials.verify_tls
        )
        self._owns_client = client is None
        self._account_id = credentials.account_id
        self._instruments: dict[str, dict[str, Any]] = {}

    # -- public API ---------------------------------------------------------

    def health(self) -> bool:
        """Read-only probe: the token must expose at least one account.

        `GetAccounts`/`GetSandboxAccounts` is the cheapest authenticated call and
        never touches orders. Checking the configured account id (when present)
        also catches a stale `QUANTDESK_TBANK_ACCOUNT_ID`.
        """
        try:
            accounts = self._accounts()
        except BrokerError:
            return False
        if not accounts:
            return False
        if self._account_id is None:
            return True
        return any(str(account.get("id")) == self._account_id for account in accounts)

    def get_balance(self) -> BrokerBalance:
        portfolio = self._portfolio()
        total = _money(portfolio.get("totalAmountPortfolio"))
        cash = 0.0
        for position in portfolio.get("positions") or []:
            if str(position.get("instrumentType")) == "currency":
                cash += _money(position.get("quantity"))
        currency = str((portfolio.get("totalAmountPortfolio") or {}).get("currency") or "rub")
        return BrokerBalance(
            currency=currency.upper(),
            cash=cash,
            equity=total,
            available=cash,
        )

    def get_positions(self) -> list[BrokerPosition]:
        positions: list[BrokerPosition] = []
        for row in self._portfolio().get("positions") or []:
            if str(row.get("instrumentType")) == "currency":
                continue
            qty = _money(row.get("quantity"))
            if qty <= 0:
                continue
            positions.append(
                BrokerPosition(
                    symbol=str(row.get("ticker") or row.get("figi") or ""),
                    qty=qty,
                    avg_price=_money(row.get("averagePositionPrice")),
                    unrealized_pnl=_money(row.get("expectedYield")),
                    side="buy",
                    mark_price=_money(row.get("currentPrice")),
                )
            )
        return positions

    def get_price(self, symbol: str) -> float:
        instrument = self._instrument(symbol)
        result = self._call(
            "MarketDataService",
            "GetLastPrices",
            {"instrumentId": [instrument["uid"]]},
        )
        for price in result.get("lastPrices") or []:
            if price.get("instrumentUid") == instrument["uid"]:
                value = _money(price.get("price"))
                if value > 0:
                    return value
        raise BrokerError(f"no T-Bank price for {symbol}")

    def place_order(self, intent: OrderIntent) -> BrokerOrder:
        instrument = self._instrument(intent.symbol)
        lot = int(instrument.get("lot") or 1)
        lots = max(1, round(intent.qty / lot))
        if intent.order_type is OrderType.LIMIT and intent.price is None:
            raise BrokerError("limit order requires price")
        payload: dict[str, Any] = {
            "accountId": self._account(),
            "instrumentId": instrument["uid"],
            "quantity": str(lots),
            "direction": "ORDER_DIRECTION_BUY"
            if intent.side.lower() == "buy"
            else "ORDER_DIRECTION_SELL",
            "orderType": "ORDER_TYPE_LIMIT"
            if intent.order_type is OrderType.LIMIT
            else "ORDER_TYPE_MARKET",
            "orderId": _order_uuid(intent.client_order_id),
            "timeInForce": "TIME_IN_FORCE_DAY",
        }
        if intent.price is not None:
            payload["price"] = _quotation(intent.price)
        service, method = (
            ("SandboxService", "PostSandboxOrder")
            if self._credentials.sandbox
            else ("OrdersService", "PostOrder")
        )
        result = self._call(service, method, payload)
        return self._to_order(
            result,
            symbol=intent.symbol,
            lot=lot,
            fallback_qty=intent.qty,
            client_order_id=intent.client_order_id,
        )

    def cancel_order(
        self,
        *,
        symbol: str,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> bool:
        broker_id = order_id or (
            _order_uuid(client_order_id) if client_order_id is not None else None
        )
        if broker_id is None:
            raise BrokerError("order_id or client_order_id is required")
        service, method = (
            ("SandboxService", "CancelSandboxOrder")
            if self._credentials.sandbox
            else ("OrdersService", "CancelOrder")
        )
        self._call(service, method, {"accountId": self._account(), "orderId": broker_id})
        return True

    def get_order(
        self,
        *,
        symbol: str,
        order_id: str | None = None,
        client_order_id: str | None = None,
    ) -> BrokerOrder | None:
        broker_id = order_id or (
            _order_uuid(client_order_id) if client_order_id is not None else None
        )
        if broker_id is None:
            raise BrokerError("order_id or client_order_id is required")
        service, method = (
            ("SandboxService", "GetSandboxOrderState")
            if self._credentials.sandbox
            else ("OrdersService", "GetOrderState")
        )
        instrument = self._instrument(symbol)
        lot = int(instrument.get("lot") or 1)
        try:
            result = self._call(
                service, method, {"accountId": self._account(), "orderId": broker_id}
            )
            return self._to_order(
                result, symbol=symbol, lot=lot, client_order_id=client_order_id or ""
            )
        except BrokerError as exc:
            if exc.code != 5:  # NOT_FOUND
                raise
        # T-Bank assigns its own orderId; the client key is echoed as orderRequestId.
        request_id = _order_uuid(client_order_id) if client_order_id is not None else broker_id
        orders_service, orders_method = (
            ("SandboxService", "GetSandboxOrders")
            if self._credentials.sandbox
            else ("OrdersService", "GetOrders")
        )
        orders = self._call(orders_service, orders_method, {"accountId": self._account()})
        for row in orders.get("orders") or []:
            if str(row.get("orderRequestId") or "") == request_id:
                return self._to_order(
                    row,
                    symbol=symbol,
                    lot=lot,
                    client_order_id=client_order_id or "",
                )
        return None

    def get_open_orders(self) -> list[BrokerOrder]:
        service, method = (
            ("SandboxService", "GetSandboxOrders")
            if self._credentials.sandbox
            else ("OrdersService", "GetOrders")
        )
        result = self._call(service, method, {"accountId": self._account()})
        orders: list[BrokerOrder] = []
        for row in result.get("orders") or []:
            if _STATUS_MAP.get(str(row.get("executionReportStatus"))) not in {
                "submitted",
                "partially_filled",
            }:
                continue
            orders.append(self._to_order(row, symbol=str(row.get("ticker") or ""), lot=1))
        return orders

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # -- internals ----------------------------------------------------------

    def _accounts(self) -> list[dict[str, Any]]:
        service, method = (
            ("SandboxService", "GetSandboxAccounts")
            if self._credentials.sandbox
            else ("UsersService", "GetAccounts")
        )
        return list(self._call(service, method, {}).get("accounts") or [])

    def _account(self) -> str:
        if self._account_id is None:
            accounts = self._accounts()
            if not accounts:
                raise BrokerError("no T-Bank account available")
            self._account_id = str(accounts[0].get("id"))
        return self._account_id

    def _portfolio(self) -> dict[str, Any]:
        service, method = (
            ("SandboxService", "GetSandboxPortfolio")
            if self._credentials.sandbox
            else ("OperationsService", "GetPortfolio")
        )
        return self._call(service, method, {"accountId": self._account()})

    def _instrument(self, symbol: str) -> dict[str, Any]:
        key = symbol.upper()
        if key in self._instruments:
            return self._instruments[key]
        for service, method, extra in (
            ("InstrumentsService", "ShareBy", {"classCode": "TQBR"}),
            ("InstrumentsService", "BondBy", {"classCode": "TQCB"}),
        ):
            try:
                result = self._call(
                    service,
                    method,
                    {
                        "idType": "INSTRUMENT_ID_TYPE_TICKER",
                        "classCode": extra["classCode"],
                        "id": key,
                    },
                )
            except BrokerError:
                continue
            instrument = result.get("instrument")
            if isinstance(instrument, dict) and instrument.get("uid"):
                self._instruments[key] = instrument
                return instrument
        raise BrokerError(f"instrument {symbol} not found in T-Bank")

    def _call(self, service: str, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.post(
                f"{self._root}/{API_PREFIX}{service}/{method}",
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._credentials.token}",
                    "Content-Type": "application/json",
                },
            )
        except httpx.HTTPError as exc:
            raise BrokerUnavailableError(f"T-Bank transport error: {exc}") from exc
        if response.status_code >= 500:
            raise BrokerUnavailableError(f"T-Bank HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise BrokerError(f"T-Bank returned non-JSON (HTTP {response.status_code})") from exc
        if response.status_code >= 400:
            message = str(body.get("message") or body.get("description") or "T-Bank error")
            if response.status_code in {401, 403}:
                raise BrokerAuthError(message, code=int(body.get("code") or 0))
            raise BrokerError(message, code=int(body.get("code") or 0))
        return body if isinstance(body, dict) else {}

    def _to_order(
        self,
        row: dict[str, Any],
        *,
        symbol: str,
        lot: int,
        fallback_qty: float = 0.0,
        client_order_id: str = "",
    ) -> BrokerOrder:
        lots_requested = int(row.get("lotsRequested") or 0)
        lots_executed = int(row.get("lotsExecuted") or 0)
        return BrokerOrder(
            order_id=str(row.get("orderId") or ""),
            client_order_id=client_order_id,
            symbol=symbol,
            side="buy" if "BUY" in str(row.get("direction") or "") else "sell",
            qty=float(lots_requested * lot) if lots_requested else fallback_qty,
            filled_qty=float(lots_executed * lot),
            avg_price=_optional_money(row.get("executedOrderPrice")),
            status=_STATUS_MAP.get(str(row.get("executionReportStatus")), "submitted"),
            raw=row,
        )


def _order_uuid(client_order_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"quantdesk:{client_order_id}"))


def _money(value: Any) -> float:
    if not isinstance(value, dict):
        return 0.0
    try:
        return float(value.get("units") or 0) + float(value.get("nano") or 0) / 1_000_000_000
    except (TypeError, ValueError):
        return 0.0


def _optional_money(value: Any) -> float | None:
    return None if not isinstance(value, dict) else _money(value)


def _quotation(value: float) -> dict[str, Any]:
    units = int(value)
    nano = round((value - units) * 1_000_000_000)
    if nano >= 1_000_000_000:
        units += 1
        nano -= 1_000_000_000
    return {"units": str(units), "nano": int(nano)}


__all__ = ["PROD_ROOT", "SANDBOX_ROOT", "TbankBroker", "TbankCredentials"]
