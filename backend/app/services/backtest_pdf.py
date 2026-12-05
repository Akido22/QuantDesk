"""PDF report for a backtest run (SPEC FR-5, M7).

Pure renderer: takes the same dict as `GET /backtests/{id}` and returns bytes.
Layout: title, key metrics, equity curve, first 50 trades.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_METRICS = (
    ("total_return_pct", "Доходность, %"),
    ("sharpe", "Sharpe"),
    ("sortino", "Sortino"),
    ("max_drawdown_pct", "Макс. просадка, %"),
    ("trades", "Сделок"),
    ("win_rate_pct", "Win rate, %"),
    ("profit_factor", "Profit factor"),
    ("fees_paid", "Комиссии"),
    ("final_equity", "Итоговое эквити"),
)


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def render_backtest_pdf(report: dict[str, Any]) -> bytes:
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"QuantDesk backtest #{report.get('run_id')}",
    )
    styles = getSampleStyleSheet()
    story: list[Any] = [
        Paragraph(f"QuantDesk — бэктест #{report.get('run_id')}", styles["Title"]),
        Spacer(1, 4 * mm),
    ]

    meta = (
        f"Стратегия: <b>{report.get('strategy_key')}</b> · TF: {report.get('timeframe')} · "
        f"Период: {(report.get('period') or {}).get('start')} — "
        f"{(report.get('period') or {}).get('end')} · "
        f"Hash: {str(report.get('result_hash'))[:16]}"
    )
    story += [Paragraph(meta, styles["Normal"]), Spacer(1, 5 * mm)]

    metrics = report.get("metrics") or {}
    rows = [["Метрика", "Значение"]] + [[label, _fmt(metrics.get(key))] for key, label in _METRICS]
    table = Table(rows, colWidths=[70 * mm, 50 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story += [table, Spacer(1, 6 * mm)]

    equity = report.get("equity") or []
    if len(equity) >= 2:
        story.append(Paragraph("Эквити", styles["Heading3"]))
        drawing = Drawing(170 * mm, 55 * mm)
        chart = LinePlot()
        chart.x = 30
        chart.y = 25
        chart.width = 130 * mm
        chart.height = 35 * mm
        chart.data = [list(enumerate(float(point.get("equity", 0.0)) for point in equity))]
        chart.lines[0].strokeColor = colors.HexColor("#059669")
        chart.lines[0].strokeWidth = 1.2
        drawing.add(chart)
        story += [drawing, Spacer(1, 5 * mm)]

    trades = report.get("trades") or []
    if trades:
        story.append(Paragraph(f"Сделки (первые {min(len(trades), 50)})", styles["Heading3"]))
        rows = [["#", "Вход", "Выход", "Сторона", "Кол-во", "P&L"]]
        for index, trade in enumerate(trades[:50], 1):
            rows.append(
                [
                    str(index),
                    str(trade.get("entry_ts", ""))[:16],
                    str(trade.get("exit_ts", ""))[:16],
                    str(trade.get("side", "")),
                    _fmt(trade.get("qty")),
                    _fmt(trade.get("pnl")),
                ]
            )
        trades_table = Table(rows, colWidths=[10 * mm, 32 * mm, 32 * mm, 16 * mm, 18 * mm, 22 * mm])
        trades_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.append(trades_table)

    document.build(story)
    return buffer.getvalue()


__all__ = ["render_backtest_pdf"]
