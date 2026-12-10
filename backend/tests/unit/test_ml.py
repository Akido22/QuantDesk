from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from sdk.ml import (
    feature_frame,
    infer_timeframe,
    load_model,
    metrics,
    predict,
    save_model,
    train_logistic,
    training_frame,
    walk_forward,
)


def _frame(rows: int = 300) -> pl.DataFrame:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    close = [100.0 + i * 0.05 + 2.0 * np.sin(i / 7.0) for i in range(rows)]
    return pl.DataFrame(
        {
            "ts": [start + timedelta(hours=i) for i in range(rows)],
            "open": close,
            "high": [value * 1.001 for value in close],
            "low": [value * 0.999 for value in close],
            "close": close,
            "volume": [1000.0 + (i % 20) * 10 for i in range(rows)],
        }
    )


def test_ml_training_and_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUANTDESK_DATA_DIR", str(tmp_path))
    frame = _frame()
    features, labels, _, _ = training_frame(frame)
    assert features.shape[1] == 9
    assert len(np.unique(labels)) == 2
    weights, bias, mean, std = train_logistic(features, labels, iterations=50)
    probabilities = predict(features, weights, bias, mean, std)
    report = metrics(labels, probabilities)
    assert 0.0 <= report["accuracy"] <= 1.0
    path = save_model(
        weights=weights,
        bias=bias,
        mean=mean,
        std=std,
        metadata={"symbol": "TEST", "horizon": 5},
    )
    model = load_model()
    assert model is not None
    assert path.exists()
    assert model.metadata["symbol"] == "TEST"


def test_ml_strategy_uses_latest_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sdk.registry import create_strategy

    monkeypatch.setenv("QUANTDESK_DATA_DIR", str(tmp_path))
    frame = _frame()
    features, labels, _, _ = training_frame(frame)
    weights, bias, mean, std = train_logistic(features, labels, iterations=50)
    save_model(weights=weights, bias=bias, mean=mean, std=std, metadata={"symbol": "TEST"})
    strategy = create_strategy("ml")
    prepared = strategy.prepare(frame)
    assert "_prob" in prepared.columns
    assert prepared.height == frame.height
    assert set(prepared.get_column("_side").unique().to_list()) <= {-1, 0, 1}


def test_ml_strategy_without_model_is_quiet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sdk.registry import create_strategy

    monkeypatch.setenv("QUANTDESK_DATA_DIR", str(tmp_path))
    strategy = create_strategy("ml")
    prepared = strategy.prepare(_frame())
    assert prepared.get_column("_side").abs().sum() == 0


def test_feature_frame_has_expected_columns() -> None:
    frame = feature_frame(_frame())
    assert "ret1" in frame.columns
    assert "rsi14" in frame.columns
    assert frame.height == 300


def test_ml_requires_both_classes() -> None:
    features = np.zeros((40, 9))
    labels = np.zeros(40)
    with pytest.raises(ValueError, match="one class"):
        train_logistic(features, labels)


def test_infer_timeframe_4h_and_1d() -> None:
    from datetime import timedelta

    start = datetime(2026, 1, 1, tzinfo=UTC)
    hourly = pl.Series([start + timedelta(hours=i) for i in range(10)])
    four_hour = pl.Series([start + timedelta(hours=4 * i) for i in range(10)])
    daily = pl.Series([start + timedelta(days=i) for i in range(10)])
    assert infer_timeframe(hourly) == "1h"
    assert infer_timeframe(four_hour) == "4h"
    assert infer_timeframe(daily) == "1d"


def test_walk_forward_returns_folds() -> None:
    features, labels, _, _ = training_frame(_frame(400))
    result = walk_forward(features, labels, windows=4, threshold=0.55, iterations=60)
    assert result["windows"] == 4
    assert len(result["folds"]) == 4
    assert 0.0 <= result["aggregate"]["accuracy"] <= 1.0
    assert all(fold["test_rows"] > 0 for fold in result["folds"])
