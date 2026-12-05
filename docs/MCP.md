# MCP-сервер QuantDesk (M7)

Сервер отдаёт инструменты QuantDesk по **Streamable HTTP** на `http://127.0.0.1:8010/mcp`.
Инструменты вызывают локальный REST API, поэтому не обходят риск-движок, лимиты и журнал.

## Запуск

```powershell
# 1) API уже запущен (run_dev.ps1 или uvicorn)
# 2) ключ и whitelist — в .env
$env:PYTHONPATH = "backend;."
.\.venv\Scripts\python.exe -m mcp_server
```

Переменные:

| Переменная | Назначение |
|---|---|
| `QUANTDESK_MCP_API_KEY` | обязательный ключ; передаётся в `X-API-Key` |
| `QUANTDESK_MCP_ALLOWED_IPS` | `127.0.0.1,::1` по умолчанию |
| `QUANTDESK_MCP_API_BASE_URL` | `http://127.0.0.1:8000` |
| `QUANTDESK_MCP_HOST` / `QUANTDESK_MCP_PORT` | `127.0.0.1:8010` |

Клиент обязан присылать `X-API-Key: <ключ>`; чужой IP получает `403`.

## Инструменты

| Инструмент | Что делает |
|---|---|
| `list_strategies` | стратегии и параметры |
| `list_instruments` | инструменты, источник, глубина истории |
| `get_bars` | OHLCV + индикаторы |
| `run_screener` | скринер по вселенной |
| `run_backtest` | бэктест (детерминированный) |
| `get_backtest_report` | отчёт: параметры, эквити, сделки |
| `list_backtests` | последние прогоны |
| `paper_account` | paper-счёт |
| `paper_positions` | paper-позиции |
| `paper_orders` | paper-ордера |
| `place_paper_order` | paper-ордер: `dry_run=true` по умолчанию, исполнение только `confirm=true` |
| `live_status` | статус live-гейта и брокера |
| `reconcile_live` | реконсиляция; `confirm=true` для запуска |

## AC «история → бэктест → отчёт»

1. `list_instruments` → выбрать `instrument_id`.
2. `get_bars` → проверить историю.
3. `run_backtest` → получить `run_id`.
4. `get_backtest_report` → эквити/сделки/метрики.

Всё без UI. Деньги: `place_paper_order`/`reconcile_live` по умолчанию dry-run.

**AC проверен 2026-12-05:** live API + MCP-клиент — 42 tools, 129 инструментов, 365 баров
BTCUSDT, бэктест run 21 (`done`, 2 сделки, +0.28%), отчёт 333 точки эквити.

## Статус

Сейчас **42 инструмента** (SPEC требует ≥ 40): данные и провайдеры, сигналы и скринер, бэктесты
(включая сравнение и CSV), оптимизация (запуск/статус/отчёт/отмена/CSV), paper, риск-лимиты,
live-гейт и kill switch, системные health/status. Деньги и изменение лимитов — только confirm=true.
