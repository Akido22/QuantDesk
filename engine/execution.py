"""Execution contract shared by paper, live and tests (SPEC FR-8).

A broker adapter knows how to sign requests and speak one exchange's JSON. The
engine knows order lifecycle rules. Nothing above this layer may call an exchange
directly: `LiveTradingService` is the only caller, and it always runs the risk
engine first (same rule as paper, ADR-008/ADR-011).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class BrokerError(RuntimeError):
    """The broker rejected the request or returned an unusable response."""

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class BrokerUnavailableError(BrokerError):
    """Transport failure or timeout: the order state is unknown."""


class BrokerAuthError(BrokerError):
    """Invalid/expired credentials."""


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"


@dataclass(frozen=True, slots=True)
class OrderIntent:
    client_order_id: str
    symbol: str
    side: str
    qty: float
    order_type: OrderType = OrderType.MARKET
    price: float | None = None
    stop: float | None = None
    take: float | None = None
    category: str = "spot"
    reduce_only: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "client_order_id": self.client_order_id,
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "order_type": self.order_type.value,
            "price": self.price,
            "stop": self.stop,
            "take": self.take,
        }


@dataclass(frozen=True, slots=True)
class BrokerOrder:
    order_id: str
    client_order_id: str
    symbol: str
    side: str
    qty: float
    filled_qty: float
    avg_price: float | None
    status: str
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BrokerPosition:
    symbol: str
    qty: float
    avg_price: float
    unrealized_pnl: float = 0.0
    side: str = "buy"
    mark_price: float = 0.0
    #: Venue-side position id when the broker needs it to close exactly (MT5).
    position_id: str = ""


@dataclass(frozen=True, slots=True)
class BrokerBalance:
    currency: str
    cash: float
    equity: float
    available: float


class ExecutionBroker(Protocol):
    name: str

    def health(self) -> bool: ...

    def get_balance(self) -> BrokerBalance: ...

    def get_positions(self) -> list[BrokerPosition]: ...

    def place_order(self, intent: OrderIntent) -> BrokerOrder: ...

    def cancel_order(
        self, *, symbol: str, order_id: str | None = None, client_order_id: str | None = None
    ) -> bool: ...

    def get_order(
        self, *, symbol: str, order_id: str | None = None, client_order_id: str | None = None
    ) -> BrokerOrder | None: ...

    def get_open_orders(self) -> list[BrokerOrder]: ...

    def get_price(self, symbol: str) -> float: ...


__all__ = [
    "BrokerAuthError",
    "BrokerBalance",
    "BrokerError",
    "BrokerOrder",
    "BrokerPosition",
    "BrokerUnavailableError",
    "ExecutionBroker",
    "OrderIntent",
    "OrderType",
]
