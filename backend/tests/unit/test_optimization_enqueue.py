from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from app.services.optimization import OptimizationService


def test_start_enqueues_instead_of_spawning_a_thread() -> None:
    calls: list[int] = []
    service = OptimizationService(
        store=cast(Any, None),
        data_dir=Path("."),
        engine=cast(Any, None),
        jobs=cast(Any, None),
        strategies=cast(Any, None),
        instruments=cast(Any, None),
        report_dir=Path("."),
        enqueue=calls.append,
    )
    service.start(42)
    assert calls == [42]
