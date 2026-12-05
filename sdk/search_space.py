"""Parameter search spaces for the five strategies (SPEC FR-6).

The space is data, not code: the API exposes it, the UI shows it, and the
optimizer samples it. Defaults stay in the strategy classes; this module only
says *what may be tuned* and within which bounds.
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass
from typing import Literal

ParamKind = Literal["int", "float", "categorical"]
ParamValue = int | float | str


@dataclass(frozen=True, slots=True)
class ParamSpec:
    name: str
    kind: ParamKind
    low: float | None = None
    high: float | None = None
    step: float | None = None
    choices: tuple[ParamValue, ...] = ()
    default: ParamValue = 0

    def values(self) -> list[ParamValue]:
        if self.kind == "categorical":
            return list(self.choices)
        if self.low is None or self.high is None:
            msg = f"{self.name}: low/high are required"
            raise ValueError(msg)
        step = self.step
        if self.kind == "int":
            step = step or 1
            return list(range(int(self.low), int(self.high) + 1, int(step)))
        step = step or 0.1
        count = round((self.high - self.low) / step) + 1
        return [round(self.low + index * step, 6) for index in range(count)]

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "low": self.low,
            "high": self.high,
            "step": self.step,
            "choices": list(self.choices),
            "default": self.default,
        }


SEARCH_SPACES: dict[str, tuple[ParamSpec, ...]] = {
    "ema_cross": (
        ParamSpec("fast", "int", 5, 30, 5, default=20),
        ParamSpec("slow", "int", 20, 100, 10, default=50),
        ParamSpec("stop_atr", "float", 1.0, 3.0, 0.5, default=2.0),
        ParamSpec("take_atr", "float", 2.0, 6.0, 0.5, default=4.0),
    ),
    "rsi_reversion": (
        ParamSpec("period", "int", 7, 21, 2, default=14),
        ParamSpec("lower", "float", 20.0, 35.0, 5.0, default=30.0),
        ParamSpec("upper", "float", 65.0, 80.0, 5.0, default=70.0),
        ParamSpec("stop_atr", "float", 1.0, 2.5, 0.5, default=1.5),
        ParamSpec("take_atr", "float", 2.0, 4.0, 1.0, default=3.0),
    ),
    "bollinger_breakout": (
        ParamSpec("period", "int", 10, 40, 5, default=20),
        ParamSpec("deviations", "float", 1.5, 3.0, 0.5, default=2.0),
        ParamSpec("stop_atr", "float", 1.0, 3.0, 0.5, default=2.0),
        ParamSpec("take_atr", "float", 2.0, 6.0, 0.5, default=4.0),
    ),
    "donchian_breakout": (
        ParamSpec("period", "int", 10, 60, 10, default=20),
        ParamSpec("stop_atr", "float", 1.0, 3.0, 0.5, default=2.0),
        ParamSpec("take_atr", "float", 2.0, 6.0, 0.5, default=4.0),
    ),
    "macd_trend": (
        ParamSpec("fast", "int", 5, 15, 5, default=12),
        ParamSpec("slow", "int", 20, 40, 10, default=26),
        ParamSpec("signal", "int", 5, 12, 1, default=9),
        ParamSpec("stop_atr", "float", 1.0, 3.0, 0.5, default=2.0),
        ParamSpec("take_atr", "float", 2.0, 6.0, 0.5, default=4.0),
    ),
}

GRID_LIMIT = 5000


class SearchSpaceError(ValueError):
    """Unknown strategy or a grid that is too large."""


def search_space(strategy_key: str) -> tuple[ParamSpec, ...]:
    specs = SEARCH_SPACES.get(strategy_key)
    if specs is None:
        msg = f"no search space for strategy {strategy_key!r}"
        raise SearchSpaceError(msg)
    return specs


def grid_size(strategy_key: str) -> int:
    total = 1
    for spec in search_space(strategy_key):
        total *= len(spec.values())
    return total


def grid(strategy_key: str) -> list[dict[str, ParamValue]]:
    specs = search_space(strategy_key)
    size = grid_size(strategy_key)
    if size > GRID_LIMIT:
        msg = f"grid has {size} combinations, limit is {GRID_LIMIT}"
        raise SearchSpaceError(msg)
    names = [spec.name for spec in specs]
    combos = itertools.product(*(spec.values() for spec in specs))
    return [dict(zip(names, combo, strict=True)) for combo in combos]


def sample_random(strategy_key: str, count: int, *, seed: int = 42) -> list[dict[str, ParamValue]]:
    specs = search_space(strategy_key)
    rng = random.Random(seed)
    seen: set[tuple[ParamValue, ...]] = set()
    result: list[dict[str, ParamValue]] = []
    attempts = 0
    limit = max(count * 20, 100)
    while len(result) < count and attempts < limit:
        attempts += 1
        chosen: dict[str, ParamValue] = {}
        for spec in specs:
            values = spec.values()
            chosen[spec.name] = values[rng.randrange(len(values))]
        key = tuple(chosen[spec.name] for spec in specs)
        if key in seen:
            continue
        seen.add(key)
        result.append(chosen)
    return result


def validate_params(strategy_key: str, params: dict[str, ParamValue]) -> bool:
    """Reject geometrically impossible combinations before wasting a backtest."""
    if strategy_key in {"ema_cross", "macd_trend"}:
        fast = params.get("fast")
        slow = params.get("slow")
        if isinstance(fast, (int, float)) and isinstance(slow, (int, float)) and fast >= slow:
            return False
    if strategy_key == "rsi_reversion":
        lower = params.get("lower")
        upper = params.get("upper")
        if isinstance(lower, (int, float)) and isinstance(upper, (int, float)) and lower >= upper:
            return False
    for name in ("fast", "slow", "period", "signal"):
        value = params.get(name)
        if isinstance(value, float) and not math.isfinite(value):
            return False
    return True


def as_dicts(strategy_key: str) -> list[dict[str, object]]:
    return [spec.as_dict() for spec in search_space(strategy_key)]
