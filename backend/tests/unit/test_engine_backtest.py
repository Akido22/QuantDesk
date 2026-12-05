from __future__ import annotations

from datetime import UTC, datetime, timedelta
from time import perf_counter

import polars as pl
import pytest

from app.models.signals import SignalSide, StrategySignal
from engine.backtest import (
    BacktestConfig,
    BacktestEngine,
    BacktestError,
    BacktestOutcome,
    StrategyLike,
)
from engine.costs import CostModel
from engine.events import BarEvent, EventQueue, FillEvent, OrderEvent
from engine.metrics import EquityPoint, compute_metrics

START = datetime(2026, 1, 1, tzinfo=UTC)


def bars(*rows: tuple[float, float, float, float], volume: float | None = 1000.0) -> list[BarEvent]:
    result = []
    for index, (open_, high, low, close) in enumerate(rows):
        result.append(
            BarEvent(
                instrument_id=1,
                ts=START + timedelta(hours=index),
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
        )
    return result


class StubStrategy:
    """Emits the same signal on every evaluated bar."""

    required_bars = 1

    def __init__(
        self,
        side: SignalSide = SignalSide.BUY,
        stop_ratio: float = 0.9,
        take_ratio: float = 1.2,
    ) -> None:
        self._side = side
        self._stop_ratio = stop_ratio
        self._take_ratio = take_ratio
        if side is SignalSide.SELL:
            # mirror the geometry: take < entry < stop
            self._stop_ratio = 2.0 - stop_ratio
            self._take_ratio = 2.0 - take_ratio

    def signals(self, frame: pl.DataFrame) -> dict[datetime, StrategySignal]:
        result: dict[datetime, StrategySignal] = {}
        for row in frame.iter_rows(named=True):
            entry = float(row["close"])
            result[row["ts"]] = StrategySignal(
                side=self._side,
                entry=entry,
                stop=entry * self._stop_ratio,
                take=entry * self._take_ratio,
                confidence=0.5,
                reasons=("stub",),
            )
        return result


class NoopStrategy:
    required_bars = 1

    def signals(self, frame: pl.DataFrame) -> dict[datetime, StrategySignal]:
        return {}


def zero_costs(**overrides: float) -> CostModel:
    values = {"commission_bps": 0.0, "spread_bps": 0.0, "slippage_bps": 0.0}
    values.update(overrides)
    return CostModel(**values)


def run(
    data: list[BarEvent],
    *,
    strategy: StrategyLike,
    config: BacktestConfig | None = None,
) -> BacktestOutcome:
    engine = BacktestEngine(strategy, config or BacktestConfig(initial_cash=10_000.0))
    return engine.run({1: data})


def test_entry_happens_at_the_next_bar_open() -> None:
    data = bars((100, 101, 99, 100), (110, 111, 109, 110), (110, 125, 109, 120))
    outcome = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(initial_cash=10_000.0, position_size_pct=50, costs=zero_costs()),
    )

    assert len(outcome.trades) == 1
    trade = outcome.trades[0]
    assert trade["entry_ts"] == data[1].ts.isoformat()
    assert trade["entry_price"] == pytest.approx(110.0)
    assert trade["exit_price"] == pytest.approx(120.0)
    assert trade["exit_reason"] == "take"


def test_take_profit_fills_at_the_take_price() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 130, 99, 125))
    outcome = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(initial_cash=10_000.0, position_size_pct=50, costs=zero_costs()),
    )
    trade = outcome.trades[0]
    assert trade["exit_reason"] == "take"
    assert trade["exit_price"] == pytest.approx(120.0)  # take = 100 * 1.2


def test_stop_gap_fills_at_the_open_not_the_stop() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (80, 82, 75, 78))
    outcome = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(initial_cash=10_000.0, position_size_pct=50, costs=zero_costs()),
    )
    trade = outcome.trades[0]
    assert trade["exit_reason"] == "stop"
    assert trade["exit_price"] == pytest.approx(80.0)


def test_partial_fill_is_capped_by_bar_volume() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100), volume=20.0)
    outcome = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(
            initial_cash=10_000.0,
            position_size_pct=100,
            costs=zero_costs(),
            participation=0.5,
        ),
    )
    assert outcome.fills[0]["qty"] == pytest.approx(10.0)


def test_max_holding_bars_closes_at_the_bar_close() -> None:
    data = bars(
        (100, 101, 99, 100),
        (100, 101, 99, 100),
        (100, 101, 99, 100),
        (100, 101, 99, 100),
    )
    outcome = run(
        data,
        strategy=StubStrategy(stop_ratio=0.5, take_ratio=2.0),
        config=BacktestConfig(
            initial_cash=10_000.0,
            position_size_pct=50,
            costs=zero_costs(),
            max_holding_bars=2,
        ),
    )
    trade = outcome.trades[0]
    assert trade["exit_reason"] == "max_holding"
    assert trade["bars_held"] == 2


def test_costs_reduce_the_result() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 130, 99, 125))
    free = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(initial_cash=10_000.0, position_size_pct=50, costs=zero_costs()),
    )
    costly = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(
            initial_cash=10_000.0,
            position_size_pct=50,
            costs=CostModel(commission_bps=20, spread_bps=10, slippage_bps=5),
        ),
    )
    assert costly.metrics["total_return_pct"] < free.metrics["total_return_pct"]
    assert costly.metrics["fees_paid"] > 0


def test_short_entry_and_take_profit_when_enabled() -> None:
    data = bars(
        (100, 101, 99, 100),
        (100, 101, 99, 100),
        (100, 100, 75, 80),
    )
    outcome = run(
        data,
        strategy=StubStrategy(side=SignalSide.SELL),
        config=BacktestConfig(
            initial_cash=10_000.0,
            participation=1.0,
            costs=zero_costs(),
            allow_shorts=True,
        ),
    )
    assert outcome.metrics["trades"] == 1
    trade = outcome.trades[0]
    assert trade["side"] == "sell"
    assert trade["entry_price"] == pytest.approx(100.0)
    assert trade["exit_price"] == pytest.approx(80.0)
    assert trade["pnl"] == pytest.approx(2_000.0)
    assert outcome.metrics["final_equity"] == pytest.approx(12_000.0)


def test_sell_signals_are_ignored_in_m3() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100))
    outcome = run(
        data,
        strategy=StubStrategy(side=SignalSide.SELL),
        config=BacktestConfig(initial_cash=10_000.0),
    )
    assert outcome.trades == []
    assert outcome.metrics["total_return_pct"] == 0.0


def test_equity_curve_has_one_point_per_timestamp() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 130, 99, 125), (125, 126, 124, 125))
    outcome = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(initial_cash=10_000.0, position_size_pct=50, costs=zero_costs()),
    )
    assert len(outcome.equity) == len(data)
    assert outcome.metrics["total_return_pct"] == pytest.approx(10.0)


def test_result_is_reproducible() -> None:
    data = bars((100, 101, 99, 100), (100, 101, 99, 100), (100, 130, 99, 125))
    config = BacktestConfig(initial_cash=10_000.0, position_size_pct=50, costs=CostModel())
    first = run(data, strategy=StubStrategy(), config=config)
    second = run(data, strategy=StubStrategy(), config=config)
    assert first.result_hash == second.result_hash
    assert first.metrics == second.metrics
    assert first.equity == second.equity

    different = run(
        data,
        strategy=StubStrategy(),
        config=BacktestConfig(
            initial_cash=10_000.0, position_size_pct=50, costs=CostModel(commission_bps=10)
        ),
    )
    assert different.result_hash != first.result_hash


def test_no_bars_raises() -> None:
    with pytest.raises(BacktestError, match="no closed bars"):
        BacktestEngine(NoopStrategy()).run({1: []})


def test_metrics_reference_values() -> None:
    points = [
        EquityPoint(
            ts=datetime(2026, 1, 1, tzinfo=UTC), equity=100.0, cash=100.0, open_positions=0
        ),
        EquityPoint(ts=datetime(2026, 1, 2, tzinfo=UTC), equity=110.0, cash=0.0, open_positions=1),
        EquityPoint(ts=datetime(2026, 1, 3, tzinfo=UTC), equity=99.0, cash=99.0, open_positions=0),
    ]
    metrics = compute_metrics(points, [], initial_cash=100.0)
    assert metrics["final_equity"] == pytest.approx(99.0)
    assert metrics["total_return_pct"] == pytest.approx(-1.0)
    assert metrics["max_drawdown_pct"] == pytest.approx(10.0)
    assert metrics["max_drawdown_days"] == 1
    assert metrics["exposure_pct"] == pytest.approx(100.0 / 3.0)
    assert metrics["trades"] == 0


def test_event_queue_is_deterministic() -> None:
    queue = EventQueue()
    ts = START
    queue.push(FillEvent(1, 1, ts, "sell", 1.0, 10.0, 0.0, "take"))
    queue.push(BarEvent(1, ts, 1.0, 2.0, 0.5, 1.5))
    queue.push(OrderEvent(1, 1, "buy", 1.0, ts, 0.5, 2.0, "entry"))
    kinds = [type(queue.pop()).__name__ for _ in range(3)]
    assert kinds == ["BarEvent", "OrderEvent", "FillEvent"]
    assert queue.empty


def test_cost_model_prices_and_commission() -> None:
    costs = CostModel(commission_bps=10, spread_bps=20, slippage_bps=10)
    buy = costs.execution_price(side="buy", reference=100.0)
    sell = costs.execution_price(side="sell", reference=100.0)
    assert buy == pytest.approx(100.0 + 0.1 + 0.1)
    assert sell == pytest.approx(100.0 - 0.1 - 0.1)
    assert costs.commission(notional=1_000.0) == pytest.approx(1.0)
    floored = CostModel(commission_bps=1, min_commission=5.0)
    assert floored.commission(notional=100.0) == pytest.approx(5.0)


def test_event_loop_speed_regression() -> None:
    """An event-driven pass over 3000 bars must stay well under the FR-5 budget."""
    from sdk.library import EmaCrossStrategy

    closes = [100.0 + (index % 17) * 0.5 for index in range(3000)]
    data = [
        BarEvent(
            instrument_id=1,
            ts=START + timedelta(hours=index),
            open=close,
            high=close + 1.0,
            low=close - 1.0,
            close=close,
            volume=1000.0,
        )
        for index, close in enumerate(closes)
    ]
    outcome = run(
        data,
        strategy=EmaCrossStrategy(),
        config=BacktestConfig(initial_cash=10_000.0, position_size_pct=50),
    )
    print(f"\n3000 bars: {outcome.duration_ms} ms, {outcome.metrics['trades']} trades")
    assert outcome.duration_ms < 10_000.0


def test_one_year_of_m1_fits_the_fr5_budget() -> None:
    """FR-5 AC: a year of M1 bars must pass in < 60 s, vectorized scan < 5 s."""
    from sdk.library import EmaCrossStrategy

    count = 365 * 24 * 60
    price = 100.0
    data: list[BarEvent] = []
    for index in range(count):
        drift = 0.00008 if (index // 20_000) % 2 == 0 else -0.00004
        price = max(1.0, price * (1.0 + drift))
        data.append(
            BarEvent(
                instrument_id=1,
                ts=START + timedelta(minutes=index),
                open=price,
                high=price * 1.0004,
                low=price * 0.9996,
                close=price,
                volume=1000.0,
            )
        )
    frame = pl.DataFrame(
        {
            "ts": [bar.ts for bar in data],
            "open": [bar.open for bar in data],
            "high": [bar.high for bar in data],
            "low": [bar.low for bar in data],
            "close": [bar.close for bar in data],
            "volume": [bar.volume for bar in data],
        }
    )
    strategy = EmaCrossStrategy()

    started = perf_counter()
    signals = strategy.signals(frame)
    vectorized = perf_counter() - started

    started = perf_counter()
    outcome = BacktestEngine(strategy, BacktestConfig(initial_cash=10_000.0)).run({1: data})
    elapsed = perf_counter() - started
    print(
        f"\nyear M1: vectorized {vectorized:.2f}s ({len(signals)} signals), "
        f"event-driven {elapsed:.2f}s ({outcome.metrics['trades']} trades)"
    )

    assert outcome.bars_processed == count
    assert len(signals) > 0
    assert vectorized < 5.0
    assert elapsed < 60.0
