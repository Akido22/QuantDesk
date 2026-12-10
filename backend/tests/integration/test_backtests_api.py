from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.data.db import create_db_engine
from app.data.migrations import apply_migrations
from app.data.parquet_store import ParquetStore
from app.main import create_app
from app.models.market import Bar, Timeframe
from app.repositories.instruments import InstrumentRepository
from tests.support import login, make_bars

START = datetime(2026, 1, 1, tzinfo=UTC)


def trending_bars(instrument_id: int) -> list[Bar]:
    """Flat, then a steady rally: EMA cross fires and the take is reached."""
    bars: list[Bar] = []
    price = 100.0
    for index in range(120):
        bars.append(
            Bar(
                instrument_id=instrument_id,
                ts=START + timedelta(hours=index),
                open=price,
                high=price + 1,
                low=price - 1,
                close=price,
                volume=1000.0,
            )
        )
    for index in range(80):
        price += 1.0
        bars.append(
            Bar(
                instrument_id=instrument_id,
                ts=START + timedelta(hours=120 + index),
                open=price - 1,
                high=price + 1,
                low=price - 2,
                close=price,
                volume=1500.0,
            )
        )
    return bars


@pytest.fixture()
def backtest_client(settings: Settings) -> Iterator[TestClient]:
    settings.ensure_directories()
    engine = create_db_engine(settings.database_path)
    try:
        apply_migrations(engine)
        instrument = InstrumentRepository(engine).get_by_symbol("MOEX:SBER")
        assert instrument is not None
        ParquetStore(settings.data_dir).write_silver_bars(
            instrument_id=instrument.id,
            timeframe=Timeframe.H1,
            bars=trending_bars(instrument.id),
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


def request_body(instrument_id: int, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "strategy_key": "ema_cross",
        "instrument_ids": [instrument_id],
        "timeframe": "1h",
        "start": "2026-01-01",
        "end": "2026-01-31",
        "initial_cash": 10_000.0,
        "position_size_pct": 100.0,
        "commission_bps": 5.0,
        "spread_bps": 2.0,
        "slippage_bps": 1.0,
    }
    body.update(overrides)
    return body


def test_run_backtest_returns_metrics_and_hash(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    response = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["status"] == "done"
    assert body["strategy_key"] == "ema_cross"
    assert body["timeframe"] == "1h"
    assert body["bars_processed"] == 200
    assert len(body["result_hash"]) == 32
    assert body["duration_ms"] > 0
    metrics = body["metrics"]
    assert metrics["trades"] >= 1
    assert "total_return_pct" in metrics
    assert "max_drawdown_pct" in metrics
    assert set(body["pnl_histogram"]) == {"lt_-5", "-5_-2", "-2_0", "0_2", "2_5", "gt_5"}


def test_report_contains_equity_trades_and_config(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    run = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()

    report = backtest_client.get(f"/api/v1/backtests/{run['run_id']}", headers=auth_headers)
    assert report.status_code == 200
    body = report.json()
    assert len(body["equity"]) == body["bars_processed"]
    assert body["trades"]
    trade = body["trades"][0]
    assert {"entry_ts", "exit_ts", "entry_price", "exit_price", "pnl", "exit_reason"} <= set(trade)
    assert body["result_hash"] == run["result_hash"]
    assert body["params"]["commission_bps"] == 5.0
    assert body["instruments"][0]["symbol"] == "MOEX:SBER"


def test_second_run_is_bit_identical(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    first = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()
    second = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()

    assert first["result_hash"] == second["result_hash"]
    assert first["metrics"] == second["metrics"]


def test_history_and_comparison(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    first = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()
    second = backtest_client.post(
        "/api/v1/backtests",
        headers=auth_headers,
        json=request_body(instrument_id, commission_bps=50.0),
    ).json()

    history = backtest_client.get("/api/v1/backtests", headers=auth_headers)
    assert history.status_code == 200
    ids = [item["run_id"] for item in history.json()]
    assert ids[:2] == [second["run_id"], first["run_id"]]

    compare = backtest_client.get(
        "/api/v1/backtests/compare",
        headers=auth_headers,
        params={"ids": f"{first['run_id']},{second['run_id']}"},
    )
    assert compare.status_code == 200
    rows = compare.json()
    assert len(rows) == 2
    assert rows[0]["result_hash"] != rows[1]["result_hash"]
    assert rows[1]["metrics"]["fees_paid"] > rows[0]["metrics"]["fees_paid"]


def test_trades_csv_export(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    run = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()
    response = backtest_client.get(
        f"/api/v1/backtests/{run['run_id']}/export.csv", headers=auth_headers
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().splitlines()
    assert lines[0].startswith("instrument_id,side,qty,entry_ts")
    assert len(lines) - 1 == run["metrics"]["trades"]


def test_backtest_requires_auth(backtest_client: TestClient) -> None:
    instrument_id = 1
    assert (
        backtest_client.post("/api/v1/backtests", json=request_body(instrument_id)).status_code
        == 401
    )
    assert backtest_client.get("/api/v1/backtests").status_code == 401


def test_unknown_strategy_is_400(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    response = backtest_client.post(
        "/api/v1/backtests",
        headers=auth_headers,
        json=request_body(instrument_id, strategy_key="astrology"),
    )
    assert response.status_code == 400
    assert "unknown strategy" in response.json()["detail"]


def test_unknown_instrument_is_400(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(999_999)
    )
    assert response.status_code == 400
    assert "unknown instrument" in response.json()["detail"]


def test_period_without_data_is_400(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    response = backtest_client.post(
        "/api/v1/backtests",
        headers=auth_headers,
        json=request_body(instrument_id, start="2027-01-01", end="2027-02-01"),
    )
    assert response.status_code == 400
    assert "no closed bars" in response.json()["detail"]


def test_unknown_run_is_404(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    assert backtest_client.get("/api/v1/backtests/9999", headers=auth_headers).status_code == 404
    assert (
        backtest_client.get("/api/v1/backtests/9999/export.csv", headers=auth_headers).status_code
        == 404
    )


def test_openapi_documents_backtests(backtest_client: TestClient) -> None:
    schema = backtest_client.get("/openapi.json").json()
    assert {
        "/api/v1/backtests",
        "/api/v1/backtests/compare",
        "/api/v1/backtests/{run_id}",
        "/api/v1/backtests/{run_id}/export.csv",
    } <= set(schema["paths"])


def test_login_still_works(backtest_client: TestClient) -> None:
    assert login(backtest_client)["Authorization"].startswith("Bearer ")


def test_report_pdf_export(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    run = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()
    response = backtest_client.get(
        f"/api/v1/backtests/{run['run_id']}/export.pdf", headers=auth_headers
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.content.startswith(b"%PDF")
    assert "backtest-" in response.headers["content-disposition"]


def test_comparison_equity_series(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instrument_id = sber_id(backtest_client, auth_headers)
    first = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()
    second = backtest_client.post(
        "/api/v1/backtests", headers=auth_headers, json=request_body(instrument_id)
    ).json()
    response = backtest_client.get(
        f"/api/v1/backtests/compare/equity?ids={first['run_id']},{second['run_id']}",
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    series = response.json()
    assert [item["run_id"] for item in series] == [first["run_id"], second["run_id"]]
    assert all(len(item["equity"]) > 1 for item in series)


def test_portfolio_allocations_use_per_instrument_strategies(
    backtest_client: TestClient, auth_headers: dict[str, str], settings: Settings
) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    ids = {item["symbol"]: int(item["id"]) for item in instruments}
    sber, eur = ids["MOEX:SBER"], ids["YF:EURUSD=X"]
    ParquetStore(settings.data_dir).write_silver_bars(
        instrument_id=eur,
        timeframe=Timeframe.H1,
        bars=make_bars(eur, start=datetime(2026, 1, 1, tzinfo=UTC)),
        source="test",
        is_delayed=False,
        volume_unit="base",
    )
    body = request_body(sber)
    body["strategy_key"] = "portfolio"
    body["instrument_ids"] = [sber, eur]
    body["allocations"] = [
        {"instrument_id": sber, "strategy_key": "ema_cross", "weight_pct": 50},
        {"instrument_id": eur, "strategy_key": "rsi_reversion", "weight_pct": 50},
    ]
    response = backtest_client.post("/api/v1/backtests", headers=auth_headers, json=body)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["strategy_key"] == "portfolio"
    report = backtest_client.get(
        f"/api/v1/backtests/{payload['run_id']}", headers=auth_headers
    ).json()
    assert report["strategy"]["key"] == "portfolio"
    assert len(report["allocations"]) == 2


def test_ml_train_endpoint(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    sber = next(item for item in instruments if item["symbol"] == "MOEX:SBER")
    response = backtest_client.post(
        "/api/v1/ml/train",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 5},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["status"] == "trained"
    assert payload["model_id"] > 0
    assert payload["metrics"]["accuracy"] >= 0.0

    listed = backtest_client.get("/api/v1/ml/models", headers=auth_headers)
    assert listed.status_code == 200
    models = listed.json()
    assert any(item["id"] == payload["model_id"] and item["is_active"] for item in models)

    status = backtest_client.get("/api/v1/ml/model", headers=auth_headers)
    assert status.status_code == 200
    assert status.json()["trained"] is True


def test_ml_activate_model(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    sber = next(item for item in instruments if item["symbol"] == "MOEX:SBER")
    first = backtest_client.post(
        "/api/v1/ml/train",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 5},
    ).json()
    second = backtest_client.post(
        "/api/v1/ml/train",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 3},
    ).json()
    activated = backtest_client.post(
        f"/api/v1/ml/models/{first['model_id']}/activate", headers=auth_headers
    )
    assert activated.status_code == 200
    models = backtest_client.get("/api/v1/ml/models", headers=auth_headers).json()
    by_id = {item["id"]: item for item in models}
    assert by_id[first["model_id"]]["is_active"] is True
    assert by_id[second["model_id"]]["is_active"] is False


def test_ml_delete_model(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    sber = next(item for item in instruments if item["symbol"] == "MOEX:SBER")
    trained = backtest_client.post(
        "/api/v1/ml/train",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 5},
    ).json()
    path = Path(trained["model_path"])
    assert path.exists()
    deleted = backtest_client.delete(
        f"/api/v1/ml/models/{trained['model_id']}", headers=auth_headers
    )
    assert deleted.status_code == 200
    models = backtest_client.get("/api/v1/ml/models", headers=auth_headers).json()
    assert all(item["id"] != trained["model_id"] for item in models)
    assert not path.exists()


def test_ml_walk_forward_endpoint(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    sber = next(item for item in instruments if item["symbol"] == "MOEX:SBER")
    response = backtest_client.post(
        "/api/v1/ml/walk-forward",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 5, "windows": 3},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["windows"] == 3
    assert len(payload["folds"]) == 3


def test_ml_prune_models(backtest_client: TestClient, auth_headers: dict[str, str]) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    sber = next(item for item in instruments if item["symbol"] == "MOEX:SBER")
    ids = []
    for horizon in (3, 5, 7):
        response = backtest_client.post(
            "/api/v1/ml/train",
            headers=auth_headers,
            json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": horizon},
        )
        ids.append(response.json()["model_id"])
    pruned = backtest_client.post("/api/v1/ml/models/prune?keep=1", headers=auth_headers)
    assert pruned.status_code == 200, pruned.text
    assert pruned.json()["count"] == 2
    models = backtest_client.get("/api/v1/ml/models", headers=auth_headers).json()
    remaining = [item for item in models if item["id"] in ids]
    assert len(remaining) == 1
    assert remaining[0]["is_active"] is True


def test_ml_delete_active_activates_previous(
    backtest_client: TestClient, auth_headers: dict[str, str]
) -> None:
    instruments = backtest_client.get("/api/v1/instruments", headers=auth_headers).json()
    sber = next(item for item in instruments if item["symbol"] == "MOEX:SBER")
    first = backtest_client.post(
        "/api/v1/ml/train",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 5},
    ).json()
    second = backtest_client.post(
        "/api/v1/ml/train",
        headers=auth_headers,
        json={"instrument_id": int(sber["id"]), "timeframe": "1h", "horizon": 7},
    ).json()
    deleted = backtest_client.delete(
        f"/api/v1/ml/models/{second['model_id']}", headers=auth_headers
    )
    assert deleted.status_code == 200
    models = backtest_client.get("/api/v1/ml/models", headers=auth_headers).json()
    by_id = {item["id"]: item for item in models}
    assert by_id[first["model_id"]]["is_active"] is True
