from __future__ import annotations

import pytest

from engine.orders import (
    ALLOWED_TRANSITIONS,
    InvalidOrderTransitionError,
    OrderState,
    OrderTracker,
    state_from_broker_status,
    transition,
)


def test_valid_transitions_and_terminal_states() -> None:
    state = transition(OrderState.NEW, OrderState.VALIDATED)
    assert state is OrderState.VALIDATED
    assert transition(state, OrderState.VALIDATED) is OrderState.VALIDATED
    state = transition(state, OrderState.SUBMITTED)
    state = transition(state, OrderState.PARTIALLY_FILLED)
    state = transition(state, OrderState.FILLED)
    assert state is OrderState.FILLED
    assert ALLOWED_TRANSITIONS[OrderState.FILLED] == frozenset()


def test_illegal_transition_raises() -> None:
    with pytest.raises(InvalidOrderTransitionError):
        transition(OrderState.FILLED, OrderState.SUBMITTED)
    with pytest.raises(InvalidOrderTransitionError):
        transition(OrderState.CANCELED, OrderState.PARTIALLY_FILLED)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("Created", OrderState.SUBMITTED),
        ("New", OrderState.SUBMITTED),
        ("PartiallyFilled", OrderState.PARTIALLY_FILLED),
        ("Filled", OrderState.FILLED),
        ("Cancelled", OrderState.CANCELED),
        ("Rejected", OrderState.REJECTED),
        ("Deactivated", OrderState.EXPIRED),
        ("weird", OrderState.SUBMITTED),
    ],
)
def test_status_mapping(status: str, expected: OrderState) -> None:
    assert state_from_broker_status(status) is expected


def test_tracker_tracks_lifecycle_and_terminal_flag() -> None:
    tracker = OrderTracker(client_order_id="abc")
    assert tracker.state is OrderState.NEW
    tracker.mark_validated()
    tracker.mark_submitted("oid-1")
    assert tracker.order_id == "oid-1"
    tracker.apply_broker_status("PartiallyFilled")
    assert not tracker.terminal
    tracker.apply_broker_status("Filled")
    assert tracker.terminal


def test_tracker_rejects_state_regression() -> None:
    tracker = OrderTracker(client_order_id="abc")
    tracker.mark_validated()
    tracker.mark_submitted("oid")
    tracker.apply_broker_status("Filled")
    with pytest.raises(InvalidOrderTransitionError):
        tracker.apply_broker_status("PartiallyFilled")
