"""Event primitives shared by backtest, paper and live (SPEC FR-5).

M3 produces `Bar` events and processes `Order`/`Fill` events. `Tick` and `Quote`
are declared for the live engine (M6) but not emitted yet.

`EventQueue` is a priority queue ordered by `(ts, priority, sequence)`: the
sequence number makes tie-breaking deterministic, which is what bit-reproducible
backtests rely on.
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum


class EventKind(IntEnum):
    BAR = 0
    ORDER = 1
    FILL = 2


@dataclass(frozen=True, slots=True)
class BarEvent:
    instrument_id: int
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    is_closed: bool = True


@dataclass(frozen=True, slots=True)
class OrderEvent:
    order_id: int
    instrument_id: int
    side: str
    qty: float
    ts: datetime
    stop: float
    take: float
    reason: str


@dataclass(frozen=True, slots=True)
class FillEvent:
    order_id: int
    instrument_id: int
    ts: datetime
    side: str
    qty: float
    price: float
    fee: float
    reason: str


Event = BarEvent | OrderEvent | FillEvent


class EventQueue:
    """Deterministic priority queue for time-ordered events."""

    def __init__(self) -> None:
        self._heap: list[tuple[datetime, int, int, Event]] = []
        self._sequence = itertools.count()

    def push(self, event: Event, *, priority: int | None = None) -> None:
        kind = _priority_of(event) if priority is None else priority
        heapq.heappush(self._heap, (event.ts, kind, next(self._sequence), event))

    def pop(self) -> Event:
        if not self._heap:
            msg = "event queue is empty"
            raise IndexError(msg)
        return heapq.heappop(self._heap)[3]

    def peek_ts(self) -> datetime | None:
        return self._heap[0][0] if self._heap else None

    @property
    def empty(self) -> bool:
        return not self._heap

    def __len__(self) -> int:
        return len(self._heap)


def _priority_of(event: Event) -> int:
    if isinstance(event, BarEvent):
        return EventKind.BAR
    if isinstance(event, OrderEvent):
        return EventKind.ORDER
    return EventKind.FILL
