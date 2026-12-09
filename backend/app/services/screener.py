"""Screener: one pass over the instrument universe (SPEC FR-4, stage M2).

The pass is deliberately simple and bounded:

1. one DuckDB query loads the last N bars of every instrument;
2. every strategy is evaluated per instrument (pure functions, no I/O);
3. a signal is persisted only if the same (strategy, instrument, side) has not
   fired inside the cooldown window;
4. the notifier is called once per stored signal.

The whole pass is synchronous: 100–1000 instruments stay inside the SPEC budget
(< 10 s on 4 vCPU), and the API returns the summary in the same request.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from time import perf_counter

import polars as pl

from app.data.duckdb_query import BarQueryEngine
from app.models.market import Timeframe
from app.models.signals import ScreenerOutcome, SignalRecord, StrategyRecord
from app.repositories.instruments import InstrumentRepository
from app.repositories.signals import SignalRepository
from app.repositories.strategies import StrategyRepository
from app.services.notifications import NotificationMessage, Notifier, format_signal_message
from sdk.registry import STRATEGY_CLASSES, create_strategy
from sdk.strategy import BaseStrategy

logger = logging.getLogger(__name__)


class UnknownStrategyError(ValueError):
    def __init__(self, keys: list[str]) -> None:
        super().__init__(f"unknown strategy keys: {', '.join(keys)}")
        self.keys = keys


class ScreenerService:
    def __init__(
        self,
        *,
        bar_engine: BarQueryEngine,
        instruments: InstrumentRepository,
        strategies: StrategyRepository,
        signals: SignalRepository,
        notifier: Notifier,
        cooldown_hours: int = 12,
        signal_ttl_hours: int = 24,
        max_bars: int = 750,
    ) -> None:
        self._bar_engine = bar_engine
        self._instruments = instruments
        self._strategies = strategies
        self._signals = signals
        self._notifier = notifier
        self._cooldown = timedelta(hours=cooldown_hours)
        self._ttl = timedelta(hours=signal_ttl_hours)
        self._max_bars = max_bars

    def run(
        self,
        timeframe: Timeframe,
        *,
        strategy_keys: list[str] | None = None,
        instrument_ids: list[int] | None = None,
        now: datetime | None = None,
    ) -> ScreenerOutcome:
        started = perf_counter()
        reference = now or datetime.now(UTC)

        pairs = self._resolve_strategies(strategy_keys)
        instruments = [
            instrument
            for instrument in self._instruments.list_active()
            if instrument_ids is None or instrument.id in instrument_ids
        ]
        self._signals.expire(before=reference)

        created: list[SignalRecord] = []
        skipped = 0
        errors = 0
        notifications = 0
        scanned = 0

        frame = self._load_bars(timeframe, [instrument.id for instrument in instruments])
        grouped = (
            {int(group["instrument_id"][0]): group for group in frame.partition_by("instrument_id")}
            if not frame.is_empty()
            else {}
        )

        for instrument in instruments:
            bars = grouped.get(instrument.id)
            if bars is None or bars.height < 5:
                continue
            scanned += 1
            for strategy_record, strategy in pairs:
                try:
                    signal = strategy.evaluate(bars)
                except Exception:
                    errors += 1
                    logger.exception(
                        "strategy failed",
                        extra={"strategy": strategy.key, "instrument": instrument.symbol},
                    )
                    continue
                if signal is None:
                    continue
                if self._signals.recent_exists(
                    strategy_id=strategy_record.id,
                    instrument_id=instrument.id,
                    side=signal.side,
                    since=reference - self._cooldown,
                ):
                    skipped += 1
                    continue
                signal_id = self._signals.insert(
                    strategy_id=strategy_record.id,
                    instrument_id=instrument.id,
                    timeframe=timeframe,
                    side=signal.side,
                    entry=signal.entry,
                    stop=signal.stop,
                    take=signal.take,
                    confidence=signal.confidence,
                    reasons=signal.reasons,
                    expires_at=(reference + self._ttl).isoformat(timespec="seconds"),
                )
                stored = self._signals.get(signal_id)
                if stored is None:  # pragma: no cover - insert just succeeded
                    continue
                created.append(stored)
                delivered, _channel = self._notifier.notify(
                    NotificationMessage(kind="signal", text=format_signal_message(stored))
                )
                if delivered:
                    notifications += 1
        duration_ms = round((perf_counter() - started) * 1000, 1)
        logger.info(
            "screener finished",
            extra={
                "timeframe": timeframe.value,
                "instruments": scanned,
                "strategies": len(pairs),
                "signals": len(created),
                "duration_ms": duration_ms,
            },
        )
        return ScreenerOutcome(
            timeframe=timeframe,
            instruments_scanned=scanned,
            strategies_run=len(pairs),
            signals_created=len(created),
            signals_skipped=skipped,
            errors=errors,
            duration_ms=duration_ms,
            notifications_sent=notifications,
            notification_channel=self._notifier.primary_channel,
            signals=tuple(created),
        )

    def _resolve_strategies(
        self, requested: list[str] | None
    ) -> list[tuple[StrategyRecord, BaseStrategy]]:
        records = self._strategies.list_active()
        if requested:
            unknown = sorted(set(requested) - set(STRATEGY_CLASSES))
            if unknown:
                raise UnknownStrategyError(unknown)
            records = [record for record in records if record.key in set(requested)]
        else:
            # One global latest model must not auto-scan every instrument.
            records = [record for record in records if record.key != "ml"]
        return [
            (record, create_strategy(record.key, record.params))
            for record in records
            if record.key in STRATEGY_CLASSES
        ]

    def _load_bars(self, timeframe: Timeframe, instrument_ids: list[int]) -> pl.DataFrame:
        if not instrument_ids:
            return pl.DataFrame()
        return self._bar_engine.latest_bars_many(
            timeframe, limit=self._max_bars, instrument_ids=instrument_ids
        )
