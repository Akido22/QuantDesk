"""The SDK must stay independent of the backend (ADR-006)."""

from __future__ import annotations

import ast
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[3] / "sdk"


def _backend_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "app" or alias.name.startswith("app."):
                    offenders.append(f"{path.name}: import {alias.name}")
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and (node.module == "app" or node.module.startswith("app."))
        ):
            offenders.append(f"{path.name}: from {node.module}")
    return offenders


def test_sdk_does_not_import_the_backend() -> None:
    offenders: list[str] = []
    for path in sorted(SDK_ROOT.rglob("*.py")):
        offenders.extend(_backend_imports(path))
    assert offenders == []


def test_sdk_public_surface_works() -> None:
    import sdk

    assert sdk.__version__
    strategy = sdk.create_strategy("ema_cross")
    assert strategy.required_bars > 0
    assert sdk.Timeframe.H1.value == "1h"
    assert sdk.SignalSide.BUY.value == "buy"
    assert len(sdk.strategy_keys()) == 5
