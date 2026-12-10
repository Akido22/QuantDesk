"""Bar-driven backtest engine (SPEC FR-5).

The engine consumes the same strategy objects the screener uses, so a strategy
cannot behave differently in research and in the journal.

Signals are prepared **vectorized, once per instrument** (`strategy.signals`),
and the event loop only executes fills — this is what makes a year of M1 bars
tractable while keeping the execution semantics honest (ADR-006):

* bars are processed in `(ts, instrument_id)` order — deterministic ties;
* a signal is produced on the **close** of a bar and executed at the **open** of
  the next bar (SPEC §19.5, no look-ahead);
* stop/take are checked intrabar against the bar's high/low, with gap handling;
* one position per instrument, long-only in M3/M4 (ADR-005);
* pending entries without a next bar are cancelled.

The event queue (`engine.events.EventQueue`) carries order/fill events with a
deterministic tie-break; tick/quote events arrive with the live engine (M6).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from time import perf_counter
from typing import Protocol, cast

import polars as pl

from engine.broker import SimulatedBroker
from engine.costs import CostModel
from engine.events import BarEvent, FillEvent, OrderEvent
from engine.metrics import EquityPoint, compute_metrics, pnl_histogram
from engine.portfolio import Portfolio
from sdk.signals import SignalSide, StrategySignal


class StrategyLike(Protocol):
    @property
    def required_bars(self) -> int: ...

    def signals(self, bars: pl.DataFrame) -> dict[datetime, StrategySignal]: ...


class BacktestError(RuntimeError):
    """The run cannot be executed (no bars, bad config)."""


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    initial_cash: float = 10_000.0
    position_size_pct: float = 100.0
    max_holding_bars: int = 0
    participation: float = 1.0
    costs: CostModel = field(default_factory=CostModel)
    allow_shorts: bool = False
    #: Optional per-instrument capital share for portfolio runs.
    position_size_pct_by_instrument: Mapping[int, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.initial_cash <= 0:
            msg = "initial_cash must be positive"
            raise ValueError(msg)
        if not 0 < self.position_size_pct <= 100:
            msg = "position_size_pct must be within (0, 100]"
            raise ValueError(msg)

    def as_dict(self) -> dict[str, object]:
        return {
            "initial_cash": self.initial_cash,
            "position_size_pct": self.position_size_pct,
            "max_holding_bars": self.max_holding_bars,
            "participation": self.participation,
            "allow_shorts": self.allow_shorts,
            "position_size_pct_by_instrument": {
                str(key): value for key, value in self.position_size_pct_by_instrument.items()
            },
            "costs": {
                "commission_bps": self.costs.commission_bps,
                "spread_bps": self.costs.spread_bps,
                "slippage_bps": self.costs.slippage_bps,
                "min_commission": self.costs.min_commission,
            },
        }


@dataclass(frozen=True, slots=True)
class PendingEntry:
    instrument_id: int
    order_id: int
    qty: float
    stop: float
    take: float
    reason: str
    side: str = "buy"


@dataclass(frozen=True, slots=True)
class BacktestOutcome:
    metrics: dict[str, float | int]
    pnl_histogram: dict[str, int]
    equity: list[dict[str, object]]
    trades: list[dict[str, object]]
    fills: list[dict[str, object]]
    bars_processed: int
    duration_ms: float
    result_hash: str


class BacktestEngine:
    def __init__(
        self,
        strategy: StrategyLike | Mapping[int, StrategyLike],
        config: BacktestConfig | None = None,
    ) -> None:
        self._strategies = dict(strategy) if isinstance(strategy, Mapping) else None
        self._strategy: StrategyLike | None = (
            None if self._strategies is not None else cast(StrategyLike, strategy)
        )
        self._config = config or BacktestConfig()

    def run(self, bars_by_instrument: dict[int, list[BarEvent]]) -> BacktestOutcome:
        started = perf_counter()
        timeline = sorted(
            (bar for bars in bars_by_instrument.values() for bar in bars),
            key=lambda bar: (bar.ts, bar.instrument_id),
        )
        if not timeline:
            raise BacktestError("no closed bars in the requested period")

        config = self._config
        portfolio = Portfolio(config.initial_cash)
        broker = SimulatedBroker(
            portfolio,
            config.costs,
            participation=config.participation,
            max_holding_bars=config.max_holding_bars,
        )
        signal_maps: dict[int, dict[datetime, StrategySignal]] = {}
        for instrument_id, bars in bars_by_instrument.items():
            if not bars:
                continue
            strategy = (
                self._strategies.get(instrument_id)
                if self._strategies is not None
                else self._strategy
            )
            if strategy is None:
                continue
            signal_maps[instrument_id] = strategy.signals(_frame(bars))

        marks: dict[int, float] = {}
        pending: dict[int, PendingEntry] = {}
        equity_points: list[EquityPoint] = []
        fills: list[dict[str, object]] = []
        bars_at_ts: list[BarEvent] = []
        current_ts: datetime | None = None
        order_id = 0

        def finalize(ts: datetime) -> None:
            nonlocal order_id
            equity_points.append(
                EquityPoint(
                    ts=ts,
                    equity=portfolio.equity(marks),
                    cash=portfolio.cash,
                    open_positions=len(portfolio.positions),
                )
            )
            for bar in bars_at_ts:
                if bar.instrument_id in portfolio.positions or bar.instrument_id in pending:
                    continue
                signal = signal_maps.get(bar.instrument_id, {}).get(bar.ts)
                if signal is None:
                    continue
                if signal.side is SignalSide.SELL:
                    if not config.allow_shorts:
                        continue
                    side = "sell"
                else:
                    side = "buy"
                pct = config.position_size_pct_by_instrument.get(
                    bar.instrument_id, config.position_size_pct
                )
                available = portfolio.cash * pct / 100.0
                if available <= 0 or bar.close <= 0:
                    continue
                qty = available / bar.close
                if qty <= 0 or not math.isfinite(qty):
                    continue
                order_id += 1
                pending[bar.instrument_id] = PendingEntry(
                    instrument_id=bar.instrument_id,
                    order_id=order_id,
                    qty=qty,
                    stop=signal.stop,
                    take=signal.take,
                    reason=f"{signal.side.value}:{signal.confidence:.2f}",
                    side=side,
                )

        for bar in timeline:
            if current_ts is None:
                current_ts = bar.ts
            if bar.ts != current_ts:
                finalize(current_ts)
                current_ts = bar.ts
                bars_at_ts = []

            order = pending.pop(bar.instrument_id, None)
            if order is not None:
                fill = broker.execute_entry(
                    OrderEvent(
                        order_id=order.order_id,
                        instrument_id=order.instrument_id,
                        side=order.side,
                        qty=order.qty,
                        ts=bar.ts,
                        stop=order.stop,
                        take=order.take,
                        reason=order.reason,
                    ),
                    bar,
                )
                if fill is not None:
                    fills.append(_fill_dict(fill))

            position = portfolio.positions.get(bar.instrument_id)
            if position is not None:
                execution = broker.check_exit(position, bar)
                if execution is not None:
                    fills.append(_fill_dict(execution.fill))

            marks[bar.instrument_id] = bar.close
            bars_at_ts.append(bar)

        if current_ts is None:  # pragma: no cover - timeline is never empty
            raise BacktestError("no bars processed")
        finalize(current_ts)

        metrics = compute_metrics(equity_points, portfolio.trades, initial_cash=config.initial_cash)
        equity = [point.as_dict() for point in equity_points]
        trades = [trade.as_dict() for trade in portfolio.trades]
        result_hash = _hash_result(metrics, equity, trades)
        return BacktestOutcome(
            metrics=metrics,
            pnl_histogram=pnl_histogram(portfolio.trades),
            equity=equity,
            trades=trades,
            fills=fills,
            bars_processed=len(timeline),
            duration_ms=round((perf_counter() - started) * 1000.0, 1),
            result_hash=result_hash,
        )


def _frame(bars: list[BarEvent]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "instrument_id": [bar.instrument_id for bar in bars],
            "ts": [bar.ts for bar in bars],
            "open": [bar.open for bar in bars],
            "high": [bar.high for bar in bars],
            "low": [bar.low for bar in bars],
            "close": [bar.close for bar in bars],
            "volume": [bar.volume for bar in bars],
        }
    )


def _fill_dict(fill: FillEvent) -> dict[str, object]:
    return {
        "order_id": fill.order_id,
        "instrument_id": fill.instrument_id,
        "ts": fill.ts.isoformat(),
        "side": fill.side,
        "qty": round(fill.qty, 10),
        "price": round(fill.price, 10),
        "fee": round(fill.fee, 10),
        "reason": fill.reason,
    }


def _hash_result(
    metrics: dict[str, float | int],
    equity: list[dict[str, object]],
    trades: list[dict[str, object]],
) -> str:
    payload = json.dumps(
        {"metrics": metrics, "equity": equity, "trades": trades},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
