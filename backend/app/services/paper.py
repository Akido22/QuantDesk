"""Paper trading + risk gate (SPEC FR-7, FR-9).

Order path (the only path that can create fills):

    API -> PaperTradingService.place_order -> RiskEngine.evaluate -> simulator
                                                        |
                                                        +-> repository (orders/fills/positions)

The simulator is this module: a paper order fills at the latest closed bar with
commission, and **nothing** here can reach a broker adapter. The risk engine is a
constructor dependency and is always called before the order is persisted, which
is what the architectural test pins down.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.core.clock import utc_now_iso
from app.data.duckdb_query import BarQueryEngine
from app.data.parquet_store import ParquetStore
from app.models.market import Timeframe
from app.repositories.audit import AuditRepository
from app.repositories.instruments import InstrumentRepository
from app.repositories.paper import PaperAccount, PaperOrder, PaperPosition, PaperRepository
from engine.risk import ACTIONS, REDUCE, REJECT, RiskEngine, RiskLimits, RiskState

DEFAULT_TIMEFRAME = Timeframe.H1


class PaperTradingError(ValueError):
    """Paper request cannot be executed (no data, unknown instrument, bad qty)."""


class PaperRiskBlockedError(PaperTradingError):
    """The risk engine rejected the order; the rejected order is persisted."""

    def __init__(self, order_id: int, reasons: tuple[str, ...]) -> None:
        super().__init__("; ".join(reasons))
        self.order_id = order_id
        self.reasons = reasons


@dataclass(frozen=True, slots=True)
class OrderRequest:
    instrument_id: int
    side: str
    qty: float
    timeframe: Timeframe = DEFAULT_TIMEFRAME
    stop: float | None = None
    take: float | None = None
    strategy_id: int | None = None
    order_type: str = "market"
    limit_price: float | None = None


def _minor(value: float) -> int:
    return round(value * 100.0)


def _value(minor: int) -> float:
    return minor / 100.0


class PaperTradingService:
    def __init__(
        self,
        *,
        store: ParquetStore,
        bars: BarQueryEngine,
        paper: PaperRepository,
        instruments: InstrumentRepository,
        audit: AuditRepository,
        risk_engine: RiskEngine | None = None,
        commission_bps: float = 5.0,
        allow_shorts: bool = False,
    ) -> None:
        self._store = store
        self._bars = bars
        self._paper = paper
        self._instruments = instruments
        self._audit = audit
        self._risk = risk_engine or RiskEngine()
        self._commission_bps = commission_bps
        self._allow_shorts = allow_shorts

    # -- reads --------------------------------------------------------------

    def account_summary(self, timeframe: Timeframe = DEFAULT_TIMEFRAME) -> dict[str, Any]:
        account = self._account()
        positions = self._paper.list_positions(account.id)
        marks = self._marks(positions, timeframe)
        equity = _value(account.cash_minor) + sum(
            position.qty * marks.get(position.instrument_id, position.avg_price)
            for position in positions
        )
        equity = self._ensure_day_start(account, equity)
        unrealized = sum(
            position.qty
            * (marks.get(position.instrument_id, position.avg_price) - position.avg_price)
            for position in positions
        )
        realized = sum(_value(position.realized_pnl_minor) for position in positions)
        day_start = _value(account.day_start_equity_minor or _minor(equity))
        return {
            "account_id": account.id,
            "broker": account.broker,
            "label": account.label,
            "mode": account.mode,
            "currency": account.currency,
            "cash": round(_value(account.cash_minor), 2),
            "equity": round(equity, 2),
            "initial_balance": round(_value(account.initial_balance_minor), 2),
            "unrealized_pnl": round(unrealized, 2),
            "realized_pnl": round(realized, 2),
            "daily_pnl": round(equity - day_start, 2),
            "open_positions": len(positions),
            "as_of": utc_now_iso(),
        }

    def list_positions(self, timeframe: Timeframe = DEFAULT_TIMEFRAME) -> list[dict[str, Any]]:
        account = self._account()
        positions = self._paper.list_positions(account.id)
        marks = self._marks(positions, timeframe)
        return [
            {
                "instrument_id": position.instrument_id,
                "symbol": position.symbol,
                "asset_class": position.asset_class,
                "qty": position.qty,
                "avg_price": round(position.avg_price, 6),
                "mark_price": round(marks.get(position.instrument_id, position.avg_price), 6),
                "unrealized_pnl": round(
                    position.qty
                    * (marks.get(position.instrument_id, position.avg_price) - position.avg_price),
                    2,
                ),
                "realized_pnl": round(_value(position.realized_pnl_minor), 2),
            }
            for position in positions
        ]

    def list_orders(self, limit: int = 100) -> list[dict[str, Any]]:
        account = self._account()
        return [_order_dict(order) for order in self._paper.list_orders(account.id, limit)]

    def limits(self) -> list[dict[str, Any]]:
        return [
            {
                "name": record.name,
                "scope": record.scope,
                "value": record.value,
                "action": record.action,
                "is_enabled": record.is_enabled,
            }
            for record in self._paper.list_limits()
            if record.scope == "global"
        ]

    # -- order path ---------------------------------------------------------

    def place_order(self, request: OrderRequest, *, actor: str) -> dict[str, Any]:
        account = self._account()
        instrument = self._instruments.get(request.instrument_id)
        if instrument is None:
            raise PaperTradingError(f"unknown instrument id {request.instrument_id}")
        if request.side not in {"buy", "sell"}:
            raise PaperTradingError(f"unsupported side {request.side!r}")
        if not math.isfinite(request.qty) or request.qty <= 0:
            raise PaperTradingError("qty must be positive")
        if request.order_type not in {"market", "limit"}:
            raise PaperTradingError(f"unsupported order type {request.order_type!r}")
        if request.order_type == "limit" and (
            request.limit_price is None or request.limit_price <= 0
        ):
            raise PaperTradingError("limit order requires a positive limit_price")

        latest = self._last_price(request.instrument_id, request.timeframe)
        if request.order_type == "limit":
            assert request.limit_price is not None
            price = request.limit_price
        else:
            price = latest
        positions = self._paper.list_positions(account.id)
        marks = self._marks(positions, request.timeframe)
        equity = _value(account.cash_minor) + sum(
            position.qty * marks.get(position.instrument_id, position.avg_price)
            for position in positions
        )
        equity = self._ensure_day_start(account, equity)
        day_start = _value(account.day_start_equity_minor or _minor(equity))
        position = next(
            (item for item in positions if item.instrument_id == request.instrument_id), None
        )
        state = RiskState(
            equity=equity,
            cash=_value(account.cash_minor),
            daily_pnl=equity - day_start,
            open_positions=len(positions),
            gross_exposure=sum(
                item.qty * marks.get(item.instrument_id, item.avg_price) for item in positions
            ),
            position_qty=0.0 if position is None else position.qty,
            position_avg_price=0.0 if position is None else position.avg_price,
        )
        decision = self._risk.evaluate(
            side=request.side,
            qty=request.qty,
            price=price,
            stop=request.stop,
            limits=self._risk_limits(request.strategy_id),
            state=state,
            allow_shorts=self._allow_shorts,
        )

        order_id = self._paper.create_order(
            client_order_id=str(uuid4()),
            account_id=account.id,
            strategy_id=request.strategy_id,
            instrument_id=request.instrument_id,
            side=request.side,
            order_type=request.order_type,
            qty=decision.qty if decision.approved else request.qty,
            price=price,
            stop=request.stop,
            take=request.take,
            status="validated",
        )
        if not decision.approved:
            self._paper.update_order(order_id, status="rejected", error="; ".join(decision.reasons))
            self._audit.record(
                actor=actor,
                action="paper.order_rejected",
                entity="order",
                entity_id=str(order_id),
                payload={
                    "instrument": instrument.symbol,
                    "side": request.side,
                    "qty": request.qty,
                    "price": price,
                    "reasons": list(decision.reasons),
                },
            )
            raise PaperRiskBlockedError(order_id, decision.reasons)

        fillable = (
            request.order_type == "market"
            or (request.side == "buy" and latest <= price)
            or (request.side == "sell" and latest >= price)
        )
        if not fillable:
            self._paper.update_order(order_id, status="pending")
            self._audit.record(
                actor=actor,
                action="paper.order_pending",
                entity="order",
                entity_id=str(order_id),
                payload={
                    "instrument": instrument.symbol,
                    "side": request.side,
                    "qty": decision.qty,
                    "limit_price": request.limit_price,
                    "last_price": latest,
                },
            )
            pending = self._paper.get_order(order_id)
            if pending is None:  # pragma: no cover - just inserted
                raise PaperTradingError("order disappeared after insert")
            return _order_dict(pending)
        fill_price = latest
        self._execute_fill(account, order_id, request, fill_price, decision.qty)
        order = self._paper.get_order(order_id)
        if order is None:  # pragma: no cover - just inserted
            raise PaperTradingError("order disappeared after insert")
        self._audit.record(
            actor=actor,
            action="paper.order_filled",
            entity="order",
            entity_id=str(order_id),
            payload={
                "instrument": instrument.symbol,
                "side": request.side,
                "qty": decision.qty,
                "price": fill_price,
                "type": request.order_type,
                "reduced": abs(decision.qty - request.qty) > 1e-9,
                "reasons": list(decision.reasons),
            },
        )
        return _order_dict(order)

    def process_pending_orders(self, timeframe: Timeframe = DEFAULT_TIMEFRAME) -> dict[str, int]:
        """Fill pending limit orders whose price has been crossed."""
        account = self._account()
        filled = 0
        rejected = 0
        for order in self._paper.list_orders_by_status(account.id, "pending"):
            try:
                latest = self._last_price(order.instrument_id, timeframe)
                crossed = (order.side == "buy" and latest <= (order.price or 0)) or (
                    order.side == "sell" and latest >= (order.price or 0)
                )
                if not crossed:
                    continue
                account = self._account()
                position = self._paper.get_position(account.id, order.instrument_id)
                if (
                    order.side == "sell"
                    and not self._allow_shorts
                    and (position is None or position.qty + 1e-9 < order.qty)
                ):
                    raise PaperTradingError("no position for pending sell")
                self._execute_fill(
                    account,
                    order.id,
                    OrderRequest(
                        instrument_id=order.instrument_id,
                        side=order.side,
                        qty=order.qty,
                        timeframe=timeframe,
                    ),
                    latest,
                    order.qty,
                )
                filled += 1
            except (PaperTradingError, AssertionError) as exc:
                self._paper.update_order(order.id, status="rejected", error=str(exc))
                rejected += 1
        if filled or rejected:
            self._audit.record(
                actor="worker",
                action="paper.pending_processed",
                entity="paper",
                payload={"filled": filled, "rejected": rejected},
            )
        return {"filled": filled, "rejected": rejected}

    def update_limits(self, limits: list[dict[str, Any]], *, actor: str) -> list[dict[str, Any]]:
        known = set(RiskLimits.__dataclass_fields__)
        for item in limits:
            name = str(item.get("name", ""))
            if name not in known or name == "actions":
                raise PaperTradingError(f"unknown risk limit {name!r}")
            action = str(item.get("action", REJECT))
            if action not in ACTIONS:
                raise PaperTradingError(f"unknown action {action!r}")
            value = float(item.get("value", 0))
            if value < 0 or not math.isfinite(value):
                raise PaperTradingError(f"invalid value for {name}")
            scope = str(item.get("scope", "global"))
            ref_id = item.get("ref_id")
            if scope not in {"global", "strategy"}:
                raise PaperTradingError(f"unknown limit scope {scope!r}")
            if scope == "strategy" and ref_id is None:
                raise PaperTradingError("strategy limit requires ref_id")
            updated = self._paper.update_limit(
                name,
                value=value,
                action=action,
                scope=scope,
                ref_id=None if scope == "global" else int(str(ref_id)),
            )
            if updated is None:
                raise PaperTradingError(f"risk limit {name!r} is not configured")
        self._audit.record(
            actor=actor,
            action="risk.limits_updated",
            entity="risk_limits",
            payload={"limits": limits},
        )
        return self.limits()

    # -- helpers ------------------------------------------------------------

    def _execute_fill(
        self,
        account: PaperAccount,
        order_id: int,
        request: OrderRequest,
        price: float,
        qty: float,
    ) -> None:
        position = self._paper.get_position(account.id, request.instrument_id)
        current_qty = 0.0 if position is None else position.qty
        current_avg = 0.0 if position is None else position.avg_price
        realized_minor = 0 if position is None else position.realized_pnl_minor
        cash_minor = account.cash_minor

        def commission(part: float) -> float:
            return part * price * self._commission_bps / 10_000.0

        fee_total = 0.0
        if request.side == "buy":
            covering = min(qty, max(-current_qty, 0.0))
            if covering > 0:
                fee = commission(covering)
                fee_total += fee
                cash_minor -= _minor(price * covering + fee)
                realized_minor += _minor((current_avg - price) * covering - fee)
            opening = qty - covering
            if opening > 0:
                fee = commission(opening)
                fee_total += fee
                cash_minor -= _minor(price * opening + fee)
        else:
            closing = min(qty, max(current_qty, 0.0))
            if closing > 0:
                fee = commission(closing)
                fee_total += fee
                cash_minor += _minor(price * closing - fee)
                realized_minor += _minor((price - current_avg) * closing - fee)
            opening = qty - closing
            if opening > 0:
                fee = commission(opening)
                fee_total += fee
                cash_minor += _minor(price * opening - fee)

        new_qty = current_qty + qty if request.side == "buy" else current_qty - qty
        if abs(new_qty) <= 1e-9:
            new_avg = 0.0
        elif current_qty == 0 or (current_qty > 0) == (new_qty > 0):
            total_abs = abs(current_qty) + abs(new_qty - current_qty)
            new_avg = (
                abs(current_qty) * current_avg + abs(new_qty - current_qty) * price
            ) / total_abs
        else:
            new_avg = price

        self._paper.add_fill(
            order_id=order_id,
            qty=qty,
            price=price,
            fee_minor=_minor(fee_total),
            fee_ccy=account.currency,
        )
        self._paper.upsert_position(
            account.id,
            request.instrument_id,
            qty=new_qty,
            avg_price=new_avg,
            realized_pnl_minor=realized_minor,
        )
        self._paper.update_account(account.id, cash_minor=cash_minor)
        self._paper.update_order(order_id, status="filled", price=price, error=None)

    def _risk_limits(self, strategy_id: int | None = None) -> RiskLimits:
        defaults = RiskLimits()
        values = {
            "max_order_notional": defaults.max_order_notional,
            "max_position_notional": defaults.max_position_notional,
            "max_open_positions": float(defaults.max_open_positions),
            "max_daily_loss": defaults.max_daily_loss,
            "max_gross_exposure": defaults.max_gross_exposure,
            "max_leverage": defaults.max_leverage,
            "max_risk_per_trade_pct": defaults.max_risk_per_trade_pct,
        }
        actions = dict(defaults.actions)
        for record in self._paper.list_limits():
            if not record.is_enabled:
                continue
            is_global = record.scope == "global"
            is_strategy = (
                strategy_id is not None
                and record.scope == "strategy"
                and record.ref_id == strategy_id
            )
            if not is_global and not is_strategy:
                continue
            if record.name in values:
                values[record.name] = record.value
            actions[record.name] = record.action
        return RiskLimits(
            max_order_notional=values["max_order_notional"],
            max_position_notional=values["max_position_notional"],
            max_open_positions=int(values["max_open_positions"]),
            max_daily_loss=values["max_daily_loss"],
            max_gross_exposure=values["max_gross_exposure"],
            max_leverage=values["max_leverage"],
            max_risk_per_trade_pct=values["max_risk_per_trade_pct"],
            actions=actions,
        )

    def _last_price(self, instrument_id: int, timeframe: Timeframe) -> float:
        frame = self._bars.latest_bars(instrument_id, timeframe, limit=1)
        if frame.is_empty():
            raise PaperTradingError(
                f"no {timeframe.value} bars for instrument {instrument_id}; sync history first"
            )
        return float(frame.get_column("close")[-1])

    def _marks(self, positions: list[PaperPosition], timeframe: Timeframe) -> dict[int, float]:
        marks: dict[int, float] = {}
        for position in positions:
            try:
                marks[position.instrument_id] = self._last_price(position.instrument_id, timeframe)
            except PaperTradingError:
                marks[position.instrument_id] = position.avg_price
        return marks

    def _account(self) -> PaperAccount:
        account = self._paper.get_paper_account()
        if account is None:
            raise PaperTradingError("paper account is not configured")
        if not account.is_enabled:
            raise PaperTradingError("paper account is disabled")
        return account

    def _ensure_day_start(self, account: PaperAccount, equity: float) -> float:
        today = datetime.now(UTC).date().isoformat()
        if account.day_start_date != today:
            self._paper.update_account(
                account.id,
                day_start_equity_minor=_minor(equity),
                day_start_date=today,
            )
            return equity
        return equity


def _order_dict(order: PaperOrder) -> dict[str, Any]:
    return {
        "id": order.id,
        "client_order_id": order.client_order_id,
        "instrument_id": order.instrument_id,
        "symbol": order.symbol,
        "side": order.side,
        "type": order.type,
        "qty": order.qty,
        "price": order.price,
        "stop": order.stop,
        "take": order.take,
        "status": order.status,
        "created_at": order.created_at,
        "updated_at": order.updated_at,
        "error": order.error,
    }


__all__ = [
    "DEFAULT_TIMEFRAME",
    "REDUCE",
    "OrderRequest",
    "PaperRiskBlockedError",
    "PaperTradingError",
    "PaperTradingService",
]
