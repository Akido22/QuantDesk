"""Public signal types of the strategy SDK (SPEC FR-4).

`app.models.signals` re-exports these, so the backend keeps a single domain type
while the SDK stays free of backend imports (ADR-006).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class SignalSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True, slots=True)
class StrategySignal:
    """What a strategy emits; validated before it can be persisted."""

    side: SignalSide
    entry: float
    stop: float
    take: float
    confidence: float
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if not all(math.isfinite(value) for value in (self.entry, self.stop, self.take)):
            msg = "entry/stop/take must be finite"
            raise ValueError(msg)
        if not 0.0 <= self.confidence <= 1.0:
            msg = f"confidence must be within [0, 1], got {self.confidence}"
            raise ValueError(msg)
        if self.side is SignalSide.BUY and not self.stop < self.entry < self.take:
            msg = "buy signal requires stop < entry < take"
            raise ValueError(msg)
        if self.side is SignalSide.SELL and not self.take < self.entry < self.stop:
            msg = "sell signal requires take < entry < stop"
            raise ValueError(msg)
        if not self.reasons:
            msg = "a signal must explain itself"
            raise ValueError(msg)
