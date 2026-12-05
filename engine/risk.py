"""Risk engine (SPEC FR-9) — pure rules, no storage, no broker.

Every paper/live order must pass through `RiskEngine.evaluate` before an
execution simulator or broker sees it (architectural test in the test suite).
The engine returns an explicit decision: approve (possibly with a reduced
quantity), or reject with machine- and human-readable reasons.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

REJECT = "reject"
REDUCE = "reduce_size"
ACTIONS = (REJECT, REDUCE)


@dataclass(frozen=True, slots=True)
class RiskLimits:
    max_order_notional: float = 20_000.0
    max_position_notional: float = 50_000.0
    max_open_positions: int = 10
    max_daily_loss: float = 2_000.0
    max_gross_exposure: float = 100_000.0
    max_leverage: float = 1.0
    max_risk_per_trade_pct: float = 2.0
    #: per-limit action; `reduce_size` shrinks the order, `reject` refuses it
    actions: dict[str, str] = field(
        default_factory=lambda: {
            "max_order_notional": REDUCE,
            "max_position_notional": REDUCE,
            "max_open_positions": REJECT,
            "max_daily_loss": REJECT,
            "max_gross_exposure": REJECT,
            "max_leverage": REJECT,
            "max_risk_per_trade_pct": REDUCE,
        }
    )


@dataclass(frozen=True, slots=True)
class RiskState:
    equity: float
    cash: float
    daily_pnl: float
    open_positions: int
    gross_exposure: float
    position_qty: float
    position_avg_price: float


@dataclass(frozen=True, slots=True)
class RiskCheck:
    name: str
    limit: float
    actual: float
    action: str
    breached: bool


@dataclass(frozen=True, slots=True)
class RiskDecision:
    approved: bool
    qty: float
    reasons: tuple[str, ...]
    checks: tuple[RiskCheck, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "approved": self.approved,
            "qty": round(self.qty, 10),
            "reasons": list(self.reasons),
            "checks": [
                {
                    "name": check.name,
                    "limit": check.limit,
                    "actual": round(check.actual, 6),
                    "action": check.action,
                    "breached": check.breached,
                }
                for check in self.checks
            ],
        }


class RiskEngine:
    """Stateless evaluator; the caller supplies limits and account state."""

    def evaluate(
        self,
        *,
        side: str,
        qty: float,
        price: float,
        stop: float | None,
        limits: RiskLimits,
        state: RiskState,
        allow_shorts: bool = False,
    ) -> RiskDecision:
        checks: list[RiskCheck] = []
        reasons: list[str] = []
        if side not in {"buy", "sell"}:
            return _reject(f"unsupported side {side!r}")
        if not math.isfinite(qty) or qty <= 0 or not math.isfinite(price) or price <= 0:
            return _reject("qty and price must be positive and finite")

        if side == "sell" and not allow_shorts:
            if qty > state.position_qty + 1e-9:
                return _reject(
                    f"short selling is disabled (position {state.position_qty:g}, sell {qty:g})"
                )
            checks.append(RiskCheck("position_qty", state.position_qty, qty, REJECT, False))
            return RiskDecision(approved=True, qty=qty, reasons=(), checks=tuple(checks))

        position_qty = state.position_qty
        if side == "sell":
            closing = min(qty, max(position_qty, 0.0))
        else:
            closing = min(qty, max(-position_qty, 0.0))
        opening = qty - closing
        if opening <= 1e-9:
            checks.append(RiskCheck("position_qty", abs(position_qty), qty, REJECT, False))
            return RiskDecision(True, qty, (), tuple(checks))

        if state.daily_pnl <= -limits.max_daily_loss:
            checks.append(
                RiskCheck("max_daily_loss", limits.max_daily_loss, -state.daily_pnl, REJECT, True)
            )
            return RiskDecision(
                False,
                0.0,
                (f"daily loss {-state.daily_pnl:.2f} exceeded limit {limits.max_daily_loss:.2f}",),
                tuple(checks),
            )

        if position_qty == 0.0 and state.open_positions >= limits.max_open_positions:
            checks.append(
                RiskCheck(
                    "max_open_positions",
                    float(limits.max_open_positions),
                    float(state.open_positions),
                    REJECT,
                    True,
                )
            )
            return RiskDecision(
                False,
                0.0,
                (f"max open positions {limits.max_open_positions} reached",),
                tuple(checks),
            )

        approved_open = opening
        approved_open, stop_reason, stop_check = self._apply_notional(
            "max_order_notional",
            limits.max_order_notional,
            approved_open,
            price,
            limits,
        )
        checks.append(stop_check)
        reasons.extend(stop_reason)

        approved_open, reason, check = self._apply_notional(
            "max_position_notional",
            limits.max_position_notional,
            approved_open,
            price,
            limits,
            base_notional=abs(position_qty * state.position_avg_price),
        )
        checks.append(check)
        if reason:
            reasons.extend(reason)

        gross_after = state.gross_exposure + approved_open * price
        if gross_after > limits.max_gross_exposure:
            if limits.actions.get("max_gross_exposure", REJECT) == REDUCE:
                room = max(0.0, limits.max_gross_exposure - state.gross_exposure)
                approved_open = room / price if price > 0 else 0.0
                reasons.append(
                    f"order reduced to stay within gross exposure {limits.max_gross_exposure:.2f}"
                )
            else:
                reasons.append(
                    f"gross exposure {gross_after:.2f} exceeds limit "
                    f"{limits.max_gross_exposure:.2f}"
                )
                approved_open = 0.0
            checks.append(
                RiskCheck(
                    "max_gross_exposure", limits.max_gross_exposure, gross_after, REJECT, True
                )
            )

        if state.equity > 0:
            leverage_after = (state.gross_exposure + approved_open * price) / state.equity
            if leverage_after > limits.max_leverage + 1e-9:
                reasons.append(
                    f"leverage {leverage_after:.2f} exceeds limit {limits.max_leverage:.2f}"
                )
                approved_open = 0.0
                checks.append(
                    RiskCheck("max_leverage", limits.max_leverage, leverage_after, REJECT, True)
                )

        if stop is not None and stop > 0 and stop != price and state.equity > 0:
            per_unit_risk = abs(price - stop)
            allowed_risk = state.equity * limits.max_risk_per_trade_pct / 100.0
            risk = per_unit_risk * approved_open
            if risk > allowed_risk:
                action = limits.actions.get("max_risk_per_trade_pct", REDUCE)
                checks.append(
                    RiskCheck(
                        "max_risk_per_trade_pct",
                        allowed_risk,
                        risk,
                        action,
                        True,
                    )
                )
                if action == REDUCE:
                    approved_open = allowed_risk / per_unit_risk if per_unit_risk > 0 else 0.0
                    reasons.append(
                        f"size reduced to keep trade risk within "
                        f"{limits.max_risk_per_trade_pct:.2f}% of equity"
                    )
                else:
                    approved_open = 0.0
                    reasons.append(f"trade risk {risk:.2f} exceeds {allowed_risk:.2f}")

        approved_qty = closing + approved_open
        if approved_qty <= 1e-9:
            return RiskDecision(
                False, 0.0, tuple(reasons) or ("order would be empty",), tuple(checks)
            )
        return RiskDecision(True, approved_qty, tuple(reasons), tuple(checks))

    def _apply_notional(
        self,
        name: str,
        limit: float,
        qty: float,
        price: float,
        limits: RiskLimits,
        *,
        base_notional: float = 0.0,
    ) -> tuple[float, tuple[str, ...], RiskCheck]:
        notional = qty * price
        actual = base_notional + notional
        if actual <= limit + 1e-9:
            return qty, (), RiskCheck(name, limit, actual, limits.actions.get(name, REJECT), False)
        action = limits.actions.get(name, REJECT)
        if action == REDUCE:
            room = max(0.0, limit - base_notional)
            reduced = room / price if price > 0 else 0.0
            return (
                reduced,
                (f"size reduced to stay within {name} {limit:.2f}",),
                RiskCheck(name, limit, actual, action, True),
            )
        return (
            0.0,
            (f"{name} {actual:.2f} exceeds limit {limit:.2f}",),
            RiskCheck(name, limit, actual, action, True),
        )


def _reject(reason: str) -> RiskDecision:
    return RiskDecision(False, 0.0, (reason,), ())
