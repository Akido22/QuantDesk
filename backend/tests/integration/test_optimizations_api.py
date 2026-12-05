from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.main import create_app
from app.models.market import Bar, Timeframe
from app.repositories.instruments import InstrumentRepository

START = datetime(2026, 1, 1, tzinfo=UTC)


def hourly_bars(instrument_id: int, days: int = 70) -> list[Bar]:
    bars: list[Bar] = []
    price = 100.0
    for index in range(days * 24):
        drift = 0.0004 if (index // 240) % 2 == 0 else -0.0002
        price = max(1.0, price * (1.0 + drift))
        bars.append(
            Bar(
                instrument_id=instrument_id,
                ts=START + timedelta(hours=index),
                open=price,
                high=price * 1.002,
                low=price * 0.998,
                close=price,
                volume=1000.0,
            )
        )
    return bars


@pytest.fixture()
def optimization_client(settings: Settings) -> Iterator[TestClient]:
    settings.ensure_directories()
    engine = create_db_engine(settings.database_path)
    try:
        apply_migrations(engine)
        instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
        assert instrument is not None
        ParquetStore(settings.data_dir).write_silver_bars(
            instrument_id=instrument.id,
            timeframe=Timeframe.H1,
            bars=hourly_bars(instrument.id),
            source="test",
            is_delayed=False,
            volume_unit="shares",
        )
    finally:
        engine.dispose()
    with TestClient(create_app(settings)) as client:
        yield client


def sber_id(client: TestClient, headers: dict[str, str]) -> int:
    instruments = client.get("/api/v1/instruments", headers=headers).json()
    return int(next(item["id"] for item in instruments if item["symbol"] == "MOEX:SBER"))


def body(instrument_id: int, **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "strategy_key": "ema_cross",
        "instrument_ids": [instrument_id],
        "timeframe": "1h",
        "start": "2026-01-01",
        "end": "2026-03-01",
        "objective": "sharpe",
        "sampler": "random",
        "trials": 4,
        "train_days": 20,
        "test_days": 10,
        "step_days": 15,
        "workers": 1,
        "initial_cash": 10_000.0,
    }
    payload.update(overrides)
    return payload


def wait_for_status(client: TestClient, headers: dict[str, str], job_id: int) -> dict[str, Any]:
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/optimizations/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        payload: dict[str, Any] = response.json()
        if payload["status"] in {"done", "cancelled", "failed"}:
            return payload
        time.sleep(0.2)
    raise AssertionError("optimization did not finish in time")


def test_create_and_complete_job(
    optimization_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(optimization_client, auth_headers)
    response = optimization_client.post(
        "/api/v1/optimizations", headers=auth_headers, json=body(instrument_id)
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]

    status = wait_for_status(optimization_client, auth_headers, job_id)
    assert status["status"] == "done", status
    assert status["status_detail"]["progress_pct"] == 100.0
    assert status["metrics"]["windows"] > 0
    assert status["best_params"] is not None

    report = optimization_client.get(f"/api/v1/optimizations/{job_id}/report", headers=auth_headers)
    assert report.status_code == 200
    payload = report.json()
    assert payload["windows_count"] > 0
    assert payload["aggregate_oos"]["windows"] > 0
    assert payload["multiple_testing"]["trials"] >= 1
    window = payload["windows"][0]
    assert {"is", "oos", "is_metrics", "oos_metrics", "best_params"} <= set(window)


def test_history_and_csv(optimization_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(optimization_client, auth_headers)
    job_id = optimization_client.post(
        "/api/v1/optimizations", headers=auth_headers, json=body(instrument_id, trials=3)
    ).json()["job_id"]
    wait_for_status(optimization_client, auth_headers, job_id)

    history = optimization_client.get("/api/v1/optimizations", headers=auth_headers)
    assert history.status_code == 200
    assert job_id in [item["job_id"] for item in history.json()]

    csv_response = optimization_client.get(
        f"/api/v1/optimizations/{job_id}/export.csv", headers=auth_headers
    )
    assert csv_response.status_code == 200
    assert csv_response.headers["content-type"].startswith("text/csv")
    lines = csv_response.text.strip().splitlines()
    assert lines[0].startswith("job_id,window,trial,phase")
    assert len(lines) > 1


def test_cancel_finished_job_is_reported(
    optimization_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(optimization_client, auth_headers)
    job_id = optimization_client.post(
        "/api/v1/optimizations", headers=auth_headers, json=body(instrument_id, trials=2)
    ).json()["job_id"]
    wait_for_status(optimization_client, auth_headers, job_id)

    response = optimization_client.post(
        f"/api/v1/optimizations/{job_id}/cancel", headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["job_id"] == job_id


def test_invalid_requests(optimization_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(optimization_client, auth_headers)
    unknown = optimization_client.post(
        "/api/v1/optimizations",
        headers=auth_headers,
        json=body(instrument_id, strategy_key="astrology"),
    )
    assert unknown.status_code == 400

    short = optimization_client.post(
        "/api/v1/optimizations",
        headers=auth_headers,
        json=body(instrument_id, start="2026-01-01", end="2026-01-10"),
    )
    assert short.status_code == 400

    zero_trials = optimization_client.post(
        "/api/v1/optimizations", headers=auth_headers, json=body(instrument_id, trials=0)
    )
    assert zero_trials.status_code == 422


def test_requires_auth(optimization_client: TestClient) -> None:
    assert optimization_client.get("/api/v1/optimizations").status_code == 401
    assert optimization_client.post("/api/v1/optimizations", json=body(1)).status_code == 401


def test_report_of_unknown_job_is_404(
    optimization_client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert (
        optimization_client.get("/api/v1/optimizations/9999", headers=auth_headers).status_code
        == 404
    )
    assert (
        optimization_client.get(
            "/api/v1/optimizations/9999/report", headers=auth_headers
        ).status_code
        == 404
    )


def test_openapi_documents_optimizations(optimization_client: TestClient) -> None:
    schema = optimization_client.get("/openapi.json").json()
    assert {
        "/api/v1/optimizations",
        "/api/v1/optimizations/{job_id}",
        "/api/v1/optimizations/{job_id}/report",
        "/api/v1/optimizations/{job_id}/cancel",
        "/api/v1/optimizations/{job_id}/export.csv",
    } <= set(schema["paths"])
