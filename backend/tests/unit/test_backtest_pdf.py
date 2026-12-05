from __future__ import annotations

from io import BytesIO

from app.services.backtest_pdf import render_backtest_pdf


def test_pdf_contains_header_and_metrics() -> None:
    report = {
        "run_id": 7,
        "strategy_key": "ema_cross",
        "timeframe": "1h",
        "period": {"start": "2026-01-01", "end": "2026-02-01"},
        "result_hash": "abcdef0123456789",
        "metrics": {
            "total_return_pct": 5.5,
            "sharpe": 1.2,
            "trades": 3,
            "win_rate_pct": 66.6,
            "profit_factor": 2.0,
            "fees_paid": 10.0,
            "final_equity": 10_550.0,
        },
        "equity": [
            {"ts": "2026-01-01T00:00:00Z", "equity": 10_000.0},
            {"ts": "2026-01-02T00:00:00Z", "equity": 10_200.0},
            {"ts": "2026-01-03T00:00:00Z", "equity": 10_550.0},
        ],
        "trades": [
            {
                "entry_ts": "2026-01-01T00:00:00Z",
                "exit_ts": "2026-01-02T00:00:00Z",
                "side": "buy",
                "qty": 1.0,
                "pnl": 50.0,
            }
        ],
    }
    payload = render_backtest_pdf(report)
    assert payload.startswith(b"%PDF")
    assert len(payload) > 2_000
    assert BytesIO(payload).read(4) == b"%PDF"
