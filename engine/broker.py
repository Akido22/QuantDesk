"""Simulated execution for the backtest (SPEC FR-5, FR-7).

Market orders only in M3. An order created on bar close is executed at the **next**
bar open, which is what prevents look-ahead bias (SPEC §19.5). Slippage and half
the spread are charged adversely; commission is a bps rate with a floor.

Liquidity: the fill is capped by `bar.volume * participation`; the unfilled part
is cancelled (IOC), which keeps partial fills explicit instead of pretending the
market is infinitely deep.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from engine.costs import BPS, CostModel
from engine.events import BarEvent, FillEvent, OrderEvent
from engine.portfolio import Portfolio, Position, Trade


@dataclass(frozen=True, slots=True)
class ExitExecution:
    fill: FillEvent
    trade: Trade


class SimulatedBroker:
    def __init__(
        self,
        portfolio: Portfolio,
        costs: CostModel,
        *,
        participation: float = 1.0,
        max_holding_bars: int = 0,
    ) -> None:
        if participation <= 0:
            msg = "participation must be positive"
            raise ValueError(msg)
        self._portfolio = portfolio
        self._costs = costs
        self._participation = participation
        self._max_holding = max_holding_bars

    @property
    def portfolio(self) -> Portfolio:
        return self._portfolio

    # -- entries ------------------------------------------------------------

    def execute_entry(self, order: OrderEvent, bar: BarEvent) -> FillEvent | None:
        side = "sell" if order.side == "sell" else "buy"
        price = self._costs.execution_price(side=side, reference=bar.open)
        qty = self._capacity(order.qty, bar)
        if qty <= 0:
            return None

        fee = self._costs.commission(notional=qty * price)
        if side == "sell":
            # 100% margin: the short notional cannot exceed available cash.
            if qty * price > self._portfolio.cash:
                qty = self._portfolio.cash / price
                fee = self._costs.commission(notional=qty * price)
        elif qty * price + fee > self._portfolio.cash:
            # shrink to what the account can actually pay, fee included
            qty = self._portfolio.cash / (price * (1.0 + self._costs.commission_bps / BPS))
            fee = self._costs.commission(notional=qty * price)
        if qty <= 0 or qty * price <= 0:
            return None

        position = Position(
            instrument_id=bar.instrument_id,
            qty=qty,
            entry_price=price,
            entry_ts=bar.ts,
            stop=order.stop,
            take=order.take,
            entry_fee=fee,
            entry_reason=order.reason,
            order_id=order.order_id,
            side=side,
        )
        self._portfolio.open_position(position)
        return FillEvent(
            order_id=order.order_id,
            instrument_id=bar.instrument_id,
            ts=bar.ts,
            side=side,
            qty=qty,
            price=price,
            fee=fee,
            reason="entry",
        )

    # -- exits --------------------------------------------------------------

    def check_exit(self, position: Position, bar: BarEvent) -> ExitExecution | None:
        position.bars_held += 1
        reference: float | None = None
        reason = ""
        is_short = position.side == "sell"
        if is_short:
            if bar.high >= position.stop:
                reference = max(bar.open, position.stop)
                reason = "stop"
            elif bar.low <= position.take:
                reference = min(bar.open, position.take)
                reason = "take"
        else:
            if bar.low <= position.stop:
                # a gap through the stop fills worse than the stop itself
                reference = min(bar.open, position.stop)
                reason = "stop"
            elif bar.high >= position.take:
                reference = max(bar.open, position.take)
                reason = "take"
        if reference is None and self._max_holding > 0 and position.bars_held >= self._max_holding:
            reference = bar.close
            reason = "max_holding"
        if reference is None:
            return None

        price = self._costs.execution_price(side="buy" if is_short else "sell", reference=reference)
        fee = self._costs.commission(notional=position.qty * price)
        trade = self._portfolio.close_position(
            instrument_id=bar.instrument_id,
            price=price,
            ts=bar.ts,
            fee=fee,
            reason=reason,
        )
        fill = FillEvent(
            order_id=position.order_id,
            instrument_id=bar.instrument_id,
            ts=bar.ts,
            side="buy" if is_short else "sell",
            qty=position.qty,
            price=price,
            fee=fee,
            reason=reason,
        )
        return ExitExecution(fill=fill, trade=trade)

    # -- helpers ------------------------------------------------------------

    def _capacity(self, requested: float, bar: BarEvent) -> float:
        if requested <= 0 or not math.isfinite(requested):
            return 0.0
        if bar.volume is None or bar.volume <= 0:
            return requested
        return min(requested, bar.volume * self._participation)
