"""Cash, positions and realized P&L (SPEC FR-5, FR-10).

Long-only in M3: sell signals are recorded by the screener but the backtest does
not open shorts (ADR-005). Money is float here because this layer is analytical;
order/P&L persistence in SQLite uses minor units (SPEC §9.8).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(slots=True)
class Position:
    instrument_id: int
    qty: float
    entry_price: float
    entry_ts: datetime
    stop: float
    take: float
    entry_fee: float
    entry_reason: str
    bars_held: int = 0
    order_id: int = 0
    side: str = "buy"


@dataclass(frozen=True, slots=True)
class Trade:
    instrument_id: int
    side: str
    qty: float
    entry_ts: datetime
    exit_ts: datetime
    entry_price: float
    exit_price: float
    gross_pnl: float
    fees: float
    pnl: float
    pnl_pct: float
    bars_held: int
    exit_reason: str

    def as_dict(self) -> dict[str, object]:
        return {
            "instrument_id": self.instrument_id,
            "side": self.side,
            "qty": round(self.qty, 10),
            "entry_ts": self.entry_ts.isoformat(),
            "exit_ts": self.exit_ts.isoformat(),
            "entry_price": round(self.entry_price, 10),
            "exit_price": round(self.exit_price, 10),
            "gross_pnl": round(self.gross_pnl, 10),
            "fees": round(self.fees, 10),
            "pnl": round(self.pnl, 10),
            "pnl_pct": round(self.pnl_pct, 6),
            "bars_held": self.bars_held,
            "exit_reason": self.exit_reason,
        }


@dataclass(slots=True)
class Portfolio:
    initial_cash: float
    cash: float = 0.0
    positions: dict[int, Position] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    fees_paid: float = 0.0
    realized_pnl: float = 0.0

    def __post_init__(self) -> None:
        if self.initial_cash <= 0:
            msg = "initial_cash must be positive"
            raise ValueError(msg)
        self.cash = self.initial_cash

    # -- position lifecycle -------------------------------------------------

    def can_afford(self, *, qty: float, price: float, fee: float) -> bool:
        return qty > 0 and qty * price + fee <= self.cash + 1e-9

    def open_position(self, position: Position) -> None:
        notional = position.qty * position.entry_price
        if position.side == "sell":
            # Short: 100% margin, proceeds are credited to cash.
            if notional > self.cash + 1e-9:
                msg = "insufficient margin to open the short"
                raise ValueError(msg)
            self.cash += notional - position.entry_fee
        else:
            if not self.can_afford(
                qty=position.qty, price=position.entry_price, fee=position.entry_fee
            ):
                msg = "insufficient cash to open the position"
                raise ValueError(msg)
            self.cash -= notional + position.entry_fee
        self.fees_paid += position.entry_fee
        self.positions[position.instrument_id] = position

    def close_position(
        self,
        *,
        instrument_id: int,
        price: float,
        ts: datetime,
        fee: float,
        reason: str,
    ) -> Trade:
        position = self.positions.pop(instrument_id)
        notional = position.qty * price
        if position.side == "sell":
            self.cash -= notional + fee
            gross = (position.entry_price - price) * position.qty
        else:
            self.cash += notional - fee
            gross = (price - position.entry_price) * position.qty
        self.fees_paid += fee
        fees = position.entry_fee + fee
        pnl = gross - fees
        self.realized_pnl += pnl
        cost_basis = position.qty * position.entry_price
        trade = Trade(
            instrument_id=instrument_id,
            side=position.side,
            qty=position.qty,
            entry_ts=position.entry_ts,
            exit_ts=ts,
            entry_price=position.entry_price,
            exit_price=price,
            gross_pnl=gross,
            fees=fees,
            pnl=pnl,
            pnl_pct=(pnl / cost_basis * 100.0) if cost_basis else 0.0,
            bars_held=position.bars_held,
            exit_reason=reason,
        )
        self.trades.append(trade)
        return trade

    # -- valuation ----------------------------------------------------------

    def equity(self, marks: dict[int, float]) -> float:
        value = self.cash
        for instrument_id, position in self.positions.items():
            mark = marks.get(instrument_id, position.entry_price)
            signed = -1.0 if position.side == "sell" else 1.0
            value += signed * position.qty * mark
        return value

    def exposure_notional(self, marks: dict[int, float]) -> float:
        return sum(
            abs(position.qty * marks.get(instrument_id, position.entry_price))
            for instrument_id, position in self.positions.items()
        )
