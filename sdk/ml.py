"""Small, dependency-light ML pipeline: features → logistic model → strategy.

Training is offline; the strategy loads `data/models/latest.json`. No sklearn:
a standardized logistic regression is enough for the first production slice and
keeps CI/install light.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from sdk.timeframe import Timeframe

FEATURES: tuple[str, ...] = (
    "ret1",
    "ret3",
    "ret5",
    "ret10",
    "vol20",
    "sma20",
    "sma50",
    "rsi14",
    "volume_z",
)


def feature_frame(bars: pl.DataFrame) -> pl.DataFrame:
    close = pl.col("close")
    data = bars.sort("ts").with_columns(
        (close / close.shift(1) - 1.0).alias("ret1"),
        (close / close.shift(3) - 1.0).alias("ret3"),
        (close / close.shift(5) - 1.0).alias("ret5"),
        (close / close.shift(10) - 1.0).alias("ret10"),
        (close.pct_change().rolling_std(20)).alias("vol20"),
        (close / close.rolling_mean(20) - 1.0).alias("sma20"),
        (close / close.rolling_mean(50) - 1.0).alias("sma50"),
        _rsi_expr(14).alias("rsi14") / 100.0,
        (
            (pl.col("volume") - pl.col("volume").rolling_mean(20))
            / pl.col("volume").rolling_std(20)
        ).alias("volume_z"),
    )
    return data.with_columns([pl.col(name).fill_null(0.0).fill_nan(0.0) for name in FEATURES])


def _rsi_expr(period: int) -> pl.Expr:
    delta = pl.col("close").diff()
    gain = pl.when(delta > 0).then(delta).otherwise(0.0)
    loss = pl.when(delta < 0).then(-delta).otherwise(0.0)
    avg_gain = gain.rolling_mean(period)
    avg_loss = loss.rolling_mean(period)
    rs = avg_gain / avg_loss
    return (100.0 - 100.0 / (1.0 + rs)).fill_null(50.0)


def training_frame(
    bars: pl.DataFrame, *, horizon: int = 5, threshold: float = 0.0
) -> tuple[np.ndarray, np.ndarray, list[datetime], list[float]]:
    data = feature_frame(bars)
    forward = pl.col("close").shift(-horizon) / pl.col("close") - 1.0
    data = data.with_columns(forward.alias("_forward"))
    valid = data.drop_nulls(subset=[*FEATURES, "_forward"])
    features = valid.select(list(FEATURES)).to_numpy().astype(np.float64)
    labels = (valid.get_column("_forward").to_numpy() > threshold).astype(np.float64)
    timestamps = [ts for ts in valid.get_column("ts").to_list() if isinstance(ts, datetime)]
    closes = valid.get_column("close").to_list()
    return features, labels, timestamps, [float(item) for item in closes]


def train_logistic(
    features: np.ndarray,
    labels: np.ndarray,
    *,
    iterations: int = 400,
    learning_rate: float = 0.1,
    l2: float = 0.01,
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    if features.shape[0] < 30 or len(np.unique(labels)) < 2:
        msg = "not enough rows or only one class to train"
        raise ValueError(msg)
    split = max(20, int(features.shape[0] * 0.8))
    train = features[:split]
    mean = train.mean(axis=0)
    std = train.std(axis=0)
    std[std == 0] = 1.0
    x = (features - mean) / std
    x = np.clip(x, -8.0, 8.0)
    y = labels.reshape(-1, 1)
    weights = np.zeros((x.shape[1], 1), dtype=np.float64)
    bias = 0.0
    for _ in range(iterations):
        logits = x @ weights + bias
        pred = 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))
        error = pred - y
        gradient = x.T @ error / x.shape[0] + l2 * weights
        weights -= learning_rate * gradient
        bias -= learning_rate * float(error.mean())
    return weights.reshape(-1), bias, mean, std


def predict(
    features: np.ndarray,
    weights: np.ndarray,
    bias: float,
    mean: np.ndarray,
    std: np.ndarray,
) -> np.ndarray:
    x = np.clip((features - mean) / std, -8.0, 8.0)
    logits = x @ weights + bias
    return np.asarray(1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0))))


def metrics(
    labels: np.ndarray, probabilities: np.ndarray, threshold: float = 0.5
) -> dict[str, float]:
    predictions = (probabilities >= threshold).astype(np.float64)
    accuracy = float((predictions == labels).mean()) if len(labels) else 0.0
    true_positive = float(((predictions == 1) & (labels == 1)).sum())
    precision = true_positive / max(1.0, float((predictions == 1).sum()))
    recall = true_positive / max(1.0, float((labels == 1).sum()))
    return {
        "accuracy": round(accuracy, 6),
        "precision": round(precision, 6),
        "recall": round(recall, 6),
    }


def fit_logistic(
    features: np.ndarray,
    labels: np.ndarray,
    *,
    iterations: int = 400,
    learning_rate: float = 0.1,
    l2: float = 0.01,
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """Fit on every supplied row (walk-forward uses this on the train window)."""
    if features.shape[0] < 20 or len(np.unique(labels)) < 2:
        msg = "not enough rows or only one class to train"
        raise ValueError(msg)
    mean = features.mean(axis=0)
    std = features.std(axis=0)
    std[std == 0] = 1.0
    x = np.clip((features - mean) / std, -8.0, 8.0)
    y = labels.reshape(-1, 1)
    weights = np.zeros((x.shape[1], 1), dtype=np.float64)
    bias = 0.0
    for _ in range(iterations):
        logits = x @ weights + bias
        pred = 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))
        error = pred - y
        weights -= learning_rate * (x.T @ error / x.shape[0] + l2 * weights)
        bias -= learning_rate * float(error.mean())
    return weights.reshape(-1), bias, mean, std


def walk_forward(
    features: np.ndarray,
    labels: np.ndarray,
    *,
    windows: int = 5,
    train_ratio: float = 0.6,
    threshold: float = 0.5,
    iterations: int = 250,
) -> dict[str, Any]:
    """Expanding-window walk-forward: train on past, test on the next block."""
    if windows < 2 or windows > 20:
        msg = "windows must be within 2..20"
        raise ValueError(msg)
    if features.shape[0] < 100 or len(np.unique(labels)) < 2:
        msg = "not enough rows or only one class for walk-forward"
        raise ValueError(msg)
    initial = max(30, int(features.shape[0] * train_ratio))
    fold_size = (features.shape[0] - initial) // windows
    if fold_size < 10:
        msg = "not enough rows for the requested number of windows"
        raise ValueError(msg)
    folds: list[dict[str, Any]] = []
    for index in range(windows):
        train_end = initial + index * fold_size
        test_end = train_end + fold_size if index < windows - 1 else features.shape[0]
        if train_end >= test_end:
            break
        try:
            weights, bias, mean, std = fit_logistic(
                features[:train_end], labels[:train_end], iterations=iterations
            )
        except ValueError:
            continue
        probabilities = predict(features[train_end:test_end], weights, bias, mean, std)
        report = metrics(labels[train_end:test_end], probabilities, threshold=threshold)
        folds.append(
            {
                "fold": index + 1,
                "train_rows": train_end,
                "test_rows": test_end - train_end,
                "metrics": report,
            }
        )
    if not folds:
        msg = "no walk-forward fold could be trained"
        raise ValueError(msg)
    aggregate = {
        key: round(float(np.mean([fold["metrics"][key] for fold in folds])), 6)
        for key in ("accuracy", "precision", "recall")
    }
    return {"windows": len(folds), "threshold": threshold, "folds": folds, "aggregate": aggregate}


def model_dir() -> Path:
    data = Path(os.environ.get("QUANTDESK_DATA_DIR", "data"))
    return data / "models"


def latest_model_path() -> Path:
    return model_dir() / "latest.json"


def save_model(
    *,
    weights: np.ndarray,
    bias: float,
    mean: np.ndarray,
    std: np.ndarray,
    metadata: dict[str, Any],
    path: Path | None = None,
) -> Path:
    target = path or latest_model_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "features": list(FEATURES),
        "weights": [round(float(item), 10) for item in weights],
        "bias": round(float(bias), 10),
        "mean": [round(float(item), 10) for item in mean],
        "std": [round(float(item), 10) for item in std],
        "metadata": metadata,
        "trained_at": datetime.now(UTC).isoformat(),
    }
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(target)
    return target


@dataclass(frozen=True, slots=True)
class Model:
    weights: np.ndarray
    bias: float
    mean: np.ndarray
    std: np.ndarray
    metadata: dict[str, Any]


def load_model(path: Path | None = None) -> Model | None:
    target = path or latest_model_path()
    if not target.exists():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        return Model(
            weights=np.asarray(payload["weights"], dtype=np.float64),
            bias=float(payload["bias"]),
            mean=np.asarray(payload["mean"], dtype=np.float64),
            std=np.asarray(payload["std"], dtype=np.float64),
            metadata=dict(payload.get("metadata", {})),
        )
    except (OSError, KeyError, ValueError, TypeError):
        return None


def probability_column(model: Model, data: pl.DataFrame) -> pl.Series:
    features = data.select(list(FEATURES)).to_numpy().astype(np.float64)
    probabilities = predict(features, model.weights, model.bias, model.mean, model.std)
    return pl.Series("_prob", probabilities, dtype=pl.Float64)


def active_model_path(instrument_id: int, timeframe: str) -> Path | None:
    """Resolve the active model for instrument/timeframe from registry.json."""
    manifest = model_dir() / "registry.json"
    if not manifest.exists():
        return None
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = payload.get(f"{instrument_id}:{timeframe}") if isinstance(payload, dict) else None
    return Path(value) if isinstance(value, str) and value else None


def infer_timeframe(timestamps: pl.Series) -> str | None:
    """Infer `1h`/`4h`/`1d` from the median spacing of bar timestamps."""
    if len(timestamps) < 3:
        return None
    values = [item for item in timestamps.to_list() if isinstance(item, datetime)]
    if len(values) < 3:
        return None
    diffs = [
        (values[index] - values[index - 1]).total_seconds()
        for index in range(1, len(values))
        if values[index] > values[index - 1]
    ]
    if not diffs:
        return None
    diffs.sort()
    median = diffs[len(diffs) // 2]
    known = [
        Timeframe.M1,
        Timeframe.M5,
        Timeframe.M15,
        Timeframe.M30,
        Timeframe.H1,
        Timeframe.H4,
        Timeframe.D1,
        Timeframe.W1,
    ]
    closest = min(known, key=lambda item: abs(item.seconds - median))
    if abs(closest.seconds - median) > closest.seconds * 0.25:
        return None
    return closest.value


__all__ = [
    "FEATURES",
    "Model",
    "active_model_path",
    "feature_frame",
    "fit_logistic",
    "infer_timeframe",
    "latest_model_path",
    "load_model",
    "metrics",
    "probability_column",
    "save_model",
    "train_logistic",
    "training_frame",
    "walk_forward",
]
