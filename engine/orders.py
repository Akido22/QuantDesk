"""Order state machine (SPEC FR-8).

The exchange is asynchronous: "submitted" does not mean "filled". This module
keeps the allowed transitions in one place and maps Bybit v5 statuses onto them,
so a bug in one adapter cannot invent a new lifecycle.
"""

from __future__ import annotations

from enum import StrEnum

from engine.execution import BrokerError


class OrderState(StrEnum):
    NEW = "new"
    VALIDATED = "validated"
    SUBMITTED = "submitted"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELED = "canceled"
    REJECTED = "rejected"
    EXPIRED = "expired"


TERMINAL_STATES = frozenset(
    {OrderState.FILLED, OrderState.CANCELED, OrderState.REJECTED, OrderState.EXPIRED}
)

ALLOWED_TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    OrderState.NEW: frozenset({OrderState.VALIDATED, OrderState.REJECTED}),
    OrderState.VALIDATED: frozenset({OrderState.SUBMITTED, OrderState.REJECTED}),
    OrderState.SUBMITTED: frozenset(
        {
            OrderState.PARTIALLY_FILLED,
            OrderState.FILLED,
            OrderState.CANCELED,
            OrderState.REJECTED,
            OrderState.EXPIRED,
        }
    ),
    OrderState.PARTIALLY_FILLED: frozenset(
        {OrderState.PARTIALLY_FILLED, OrderState.FILLED, OrderState.CANCELED, OrderState.EXPIRED}
    ),
    OrderState.FILLED: frozenset(),
    OrderState.CANCELED: frozenset(),
    OrderState.REJECTED: frozenset(),
    OrderState.EXPIRED: frozenset(),
}

_STATUS_MAP = {
    "created": OrderState.SUBMITTED,
    "new": OrderState.SUBMITTED,
    "untriggered": OrderState.SUBMITTED,
    "submitted": OrderState.SUBMITTED,
    "partiallyfilled": OrderState.PARTIALLY_FILLED,
    "partially_filled": OrderState.PARTIALLY_FILLED,
    "filled": OrderState.FILLED,
    "cancelled": OrderState.CANCELED,
    "canceled": OrderState.CANCELED,
    "pendingcancel": OrderState.SUBMITTED,
    "rejected": OrderState.REJECTED,
    "deactivated": OrderState.EXPIRED,
    "expired": OrderState.EXPIRED,
}


class InvalidOrderTransitionError(BrokerError):
    def __init__(self, current: OrderState, target: OrderState) -> None:
        super().__init__(f"cannot move order from {current.value} to {target.value}")
        self.current = current
        self.target = target


def transition(current: OrderState, target: OrderState) -> OrderState:
    """Apply one transition; raising is safer than silently accepting a regression."""
    if target is current:
        return current
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidOrderTransitionError(current, target)
    return target


def state_from_broker_status(status: str) -> OrderState:
    return _STATUS_MAP.get(status.replace(" ", "").lower(), OrderState.SUBMITTED)


class OrderTracker:
    """Keeps one order's state; idempotent by `client_order_id`."""

    def __init__(self, *, client_order_id: str) -> None:
        self.client_order_id = client_order_id
        self.state = OrderState.NEW
        self.order_id: str | None = None

    def mark_validated(self) -> OrderState:
        self.state = transition(self.state, OrderState.VALIDATED)
        return self.state

    def mark_submitted(self, broker_order_id: str) -> OrderState:
        self.state = transition(self.state, OrderState.SUBMITTED)
        self.order_id = broker_order_id
        return self.state

    def apply_broker_status(self, status: str) -> OrderState:
        target = state_from_broker_status(status)
        self.state = transition(self.state, target)
        return self.state

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES


__all__ = [
    "ALLOWED_TRANSITIONS",
    "TERMINAL_STATES",
    "InvalidOrderTransitionError",
    "OrderState",
    "OrderTracker",
    "state_from_broker_status",
    "transition",
]
