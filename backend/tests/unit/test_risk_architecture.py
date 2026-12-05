"""FR-9 AC: no order can bypass the risk engine (architectural test)."""

from __future__ import annotations

import ast
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2] / "app"


def _risk_importers() -> list[str]:
    offenders: list[str] = []
    for path in APP_ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                modules = [node.module]
            if any(
                module == "engine.risk" or module.startswith("engine.risk.") for module in modules
            ):
                relative = path.relative_to(APP_ROOT).as_posix()
                if relative not in {"services/paper.py", "services/live.py"}:
                    offenders.append(relative)
    return sorted(set(offenders))


def test_only_the_paper_and_live_services_import_the_risk_engine() -> None:
    assert _risk_importers() == []


def test_place_order_requires_a_risk_decision() -> None:
    """The service must call the risk engine before it persists an order."""
    from app.services.paper import PaperTradingService

    assert "place_order" in PaperTradingService.__dict__
    source = Path(PaperTradingService.__module__.replace(".", "/") + ".py")
    text = (Path(__file__).resolve().parents[2] / source).read_text(encoding="utf-8")
    assert "self._risk.evaluate(" in text
    # the call precedes order creation; the fill happens only after approval
    risk_call = text.index("self._risk.evaluate(")
    create_call = text.index("self._paper.create_order(")
    fill_call = text.index("self._execute_fill(")
    assert risk_call < create_call < fill_call


def test_live_order_goes_through_risk_before_the_broker() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / "app/services/live.py").read_text(encoding="utf-8")
    assert "self._risk.evaluate(" in text
    assert text.index("self._risk.evaluate(") < text.index("broker.place_order(")


def test_only_the_paper_service_imports_the_risk_engine() -> None:
    # Backwards-compatible alias: the invariant now covers paper and live.
    assert _risk_importers() == []
