from __future__ import annotations

import pytest

from engine.risk import (
    REDUCE,
    REJECT,
    RiskDecision,
    RiskEngine,
    RiskLimits,
    RiskState,
)

PRICE = 100.0
BASE_LIMITS = RiskLimits()
BASE_STATE = RiskState(
    equity=100_000.0,
    cash=100_000.0,
    daily_pnl=0.0,
    open_positions=0,
    gross_exposure=0.0,
    position_qty=0.0,
    position_avg_price=0.0,
)
ENGINE = RiskEngine()


def decide(
    *,
    side: str = "buy",
    qty: float = 10.0,
    price: float = PRICE,
    stop: float | None = None,
    limits: RiskLimits = BASE_LIMITS,
    state: RiskState = BASE_STATE,
) -> RiskDecision:
    return ENGINE.evaluate(side=side, qty=qty, price=price, stop=stop, limits=limits, state=state)


def test_simple_buy_is_approved() -> None:
    decision = decide()
    assert decision.approved
    assert decision.qty == 10.0
    assert decision.reasons == ()
    assert decision.as_dict()["approved"] is True


def test_invalid_side_qty_price_are_rejected() -> None:
    assert not decide(side="hold").approved
    assert not decide(qty=0).approved
    assert not decide(qty=float("nan")).approved
    assert not decide(price=0).approved


def test_order_notional_is_reduced() -> None:
    limits = RiskLimits(max_order_notional=1_000.0, actions={"max_order_notional": REDUCE})
    decision = decide(qty=20.0, limits=limits)
    assert decision.approved
    assert decision.qty == pytest.approx(10.0)
    assert any("max_order_notional" in reason for reason in decision.reasons)


def test_order_notional_can_reject() -> None:
    limits = RiskLimits(max_order_notional=1_000.0, actions={"max_order_notional": REJECT})
    decision = decide(qty=20.0, limits=limits)
    assert not decision.approved
    assert decision.qty == 0.0


def test_position_notional_is_reduced_with_existing_position() -> None:
    limits = RiskLimits(
        max_position_notional=5_000.0,
        actions={"max_position_notional": REDUCE},
    )
    state = RiskState(
        equity=100_000.0,
        cash=95_000.0,
        daily_pnl=0.0,
        open_positions=1,
        gross_exposure=4_000.0,
        position_qty=40.0,
        position_avg_price=100.0,
    )
    decision = decide(qty=30.0, limits=limits, state=state)
    assert decision.approved
    assert decision.qty == pytest.approx(10.0)


def test_max_open_positions_rejects_new_position() -> None:
    limits = RiskLimits(max_open_positions=2)
    state = RiskState(
        equity=100_000.0,
        cash=90_000.0,
        daily_pnl=0.0,
        open_positions=2,
        gross_exposure=10_000.0,
        position_qty=0.0,
        position_avg_price=0.0,
    )
    decision = decide(limits=limits, state=state)
    assert not decision.approved
    assert "max open positions" in decision.reasons[0]


def test_existing_position_does_not_consume_open_slots() -> None:
    limits = RiskLimits(max_open_positions=1)
    state = RiskState(
        equity=100_000.0,
        cash=90_000.0,
        daily_pnl=0.0,
        open_positions=1,
        gross_exposure=10_000.0,
        position_qty=10.0,
        position_avg_price=100.0,
    )
    assert decide(qty=1.0, limits=limits, state=state).approved


def test_daily_loss_limit_rejects_orders() -> None:
    limits = RiskLimits(max_daily_loss=500.0)
    state = RiskState(
        equity=99_000.0,
        cash=99_000.0,
        daily_pnl=-600.0,
        open_positions=0,
        gross_exposure=0.0,
        position_qty=0.0,
        position_avg_price=0.0,
    )
    decision = decide(limits=limits, state=state)
    assert not decision.approved
    assert "daily loss" in decision.reasons[0]


def test_trade_risk_is_reduced_when_stop_is_given() -> None:
    limits = RiskLimits(max_risk_per_trade_pct=1.0)
    decision = decide(qty=100.0, stop=90.0, limits=limits)
    assert decision.approved
    assert decision.qty == pytest.approx(100.0)  # 100 * 10 = 1000 = 1% of 100k
    tighter = decide(qty=200.0, stop=90.0, limits=limits)
    assert tighter.qty == pytest.approx(100.0)
    assert any("trade risk" in reason for reason in tighter.reasons)


def test_trade_risk_reject_action() -> None:
    limits = RiskLimits(
        max_risk_per_trade_pct=0.5,
        actions={"max_risk_per_trade_pct": REJECT},
    )
    decision = decide(qty=100.0, stop=90.0, limits=limits)
    assert not decision.approved


def test_gross_exposure_reject_and_reduce() -> None:
    reject_limits = RiskLimits(max_gross_exposure=5_000.0, actions={"max_gross_exposure": REJECT})
    rejected = decide(qty=100.0, limits=reject_limits)
    assert not rejected.approved

    reduce_limits = RiskLimits(max_gross_exposure=5_000.0, actions={"max_gross_exposure": REDUCE})
    state = RiskState(
        equity=100_000.0,
        cash=95_000.0,
        daily_pnl=0.0,
        open_positions=1,
        gross_exposure=2_000.0,
        position_qty=20.0,
        position_avg_price=100.0,
    )
    reduced = decide(qty=100.0, limits=reduce_limits, state=state)
    assert reduced.approved
    assert reduced.qty == pytest.approx(30.0)


def test_leverage_limit_rejects() -> None:
    limits = RiskLimits(max_leverage=0.5)
    state = RiskState(
        equity=10_000.0,
        cash=10_000.0,
        daily_pnl=0.0,
        open_positions=0,
        gross_exposure=4_000.0,
        position_qty=0.0,
        position_avg_price=0.0,
    )
    decision = decide(qty=100.0, limits=limits, state=state)
    assert not decision.approved
    assert "leverage" in decision.reasons[0]


def test_sell_within_position_is_approved_and_short_is_rejected() -> None:
    state = RiskState(
        equity=100_000.0,
        cash=90_000.0,
        daily_pnl=0.0,
        open_positions=1,
        gross_exposure=10_000.0,
        position_qty=10.0,
        position_avg_price=100.0,
    )
    assert decide(side="sell", qty=10.0, state=state).approved
    short = decide(side="sell", qty=11.0, state=state)
    assert not short.approved
    assert "short selling" in short.reasons[0]


def test_check_payload_is_complete() -> None:
    decision = decide(qty=20.0, limits=RiskLimits(max_order_notional=1_000.0))
    payload = decision.as_dict()
    assert payload["approved"] is True
    checks = payload["checks"]
    assert isinstance(checks, list)
    assert all({"name", "limit", "actual", "action", "breached"} <= set(item) for item in checks)


def test_zero_equity_skips_leverage_and_trade_risk() -> None:
    state = RiskState(
        equity=0.0,
        cash=0.0,
        daily_pnl=0.0,
        open_positions=0,
        gross_exposure=0.0,
        position_qty=0.0,
        position_avg_price=0.0,
    )
    decision = decide(qty=1.0, stop=90.0, state=state)
    assert decision.approved
    assert all(check.name != "max_leverage" for check in decision.checks)
