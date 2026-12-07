# QuantDesk

Self-hosted платформа алготрейдинга: данные → сигналы → бэктест → paper → live.
Веб-интерфейс, нативный запуск на Windows, без Docker, без Redis и без серверных БД.

> **Статус: M5 «Paper + риск» закрыт.** Работают данные (4 источника, bronze/silver, DuckDB),
> 14 индикаторов, пять стратегий, скринер, журнал сигналов, бэктест, walk-forward
> оптимизация и paper-счёт: виртуальные ордера проходят обязательный риск-движок, лимиты
> правятся в UI и аудируются. Telegram доставляет сообщения. Live ещё нет.
>
> Не является инвестиционной рекомендацией. Торгуете на свой риск.

## Требования

| Компонент | Версия | Зачем |
|---|---|---|
| Windows | 10/11 | основная платформа (SPEC §7); MT5 работает только здесь |
| Python | 3.12+ | `backend/`, `worker/`, `engine/`, `sdk/`, `mt5_bridge/`; CI проверяет 3.12 |
| Node.js | 22.12+ | Vite 7, React 19, `lightweight-charts` 5 |
| PowerShell | 5.1+ | `run_dev.ps1` совместим и с Windows PowerShell 5.1, и с pwsh 7 |

Ключи API для запуска не нужны. Docker, Redis, PostgreSQL и терминал MT5 не обязательны:
без терминала мост сообщает `terminal_available=false`, а форекс берётся из Yahoo (`EURUSD=X`).
Telegram-ключи тоже не нужны: без них канал — заглушка, которая логирует сообщения.

## Быстрый старт

```powershell
.\run_dev.ps1
```

Скрипт создаёт `.venv`, ставит `pip`- и `npm`-зависимости, генерирует `.env` со случайным
`QUANTDESK_SECRET_KEY` и поднимает четыре процесса: API, worker, `mt5_bridge` и Vite.
Логин администратора — `QUANTDESK_ADMIN_EMAIL` / `QUANTDESK_ADMIN_PASSWORD` из `.env`
(в шаблоне `admin@quantdesk.local` / `admin-dev-password`, поменяйте их).

| Что | Адрес |
|---|---|
| UI | http://127.0.0.1:5173 |
| API + Swagger UI | http://127.0.0.1:8000/docs |
| Liveness / readiness | `/healthz` · `/readyz` |
| Статус (WS) | `ws://127.0.0.1:5173/ws/status` через прокси Vite |
| MT5-мост | http://127.0.0.1:6600/healthz |

Остановка — `Ctrl+C`; скрипт гасит все процессы. Флаги: `-SkipInstall`, `-ApiPort`, `-WebPort`,
`-BridgePort`, `-Reload`, `-NoBridge`.

### Если `.ps1` блокируется политикой (SRP)

Первый запуск `run_dev.ps1` нужен только для установки зависимостей. Дальше — один файл:

```text
start.cmd
```

Он поднимает API (8000), worker, UI (5173) и — если запущен MT5-терминал и есть пакет MetaTrader5 — мост MT5 (6600), из `.venv` и `frontend/dist`, без PowerShell.
Логи — `logs/dev-api.log`, `logs/dev-worker.log`, `logs/dev-ui.log`. Остановка — `Ctrl+C`
или закрыть окно. Если `dist` ещё не собран, launcher возьмёт Vite.

### Первые данные и первые сигналы

```powershell
# 1. зарегистрировать юниверс (MOEX по обороту, Binance по объёму, US/ETF и FX из Yahoo)
python -m scripts.discover_universe --moex 60 --binance 35

# 2. загрузить 1h-историю (пропускает уже загруженные инструменты)
python -m scripts.ingest_universe --days 60

# 3. открыть /signals и нажать «Запустить скринер» (или POST /api/v1/screener/run)
```

Первый бэктест: откройте **Бэктесты** (`/backtests`), выберите стратегию, инструмент, период и
нажмите «Запустить бэктест». Отчёт покажет эквити, просадку, метрики и сделки; CSV выгружается
кнопкой. Два прогона можно отметить в списке и сравнить по метрикам.

Первая оптимизация: **Оптимизация** (`/optimizations`) — стратегия, инструмент, сэмплер
(grid/random/optuna), число испытаний, окна IS/OOS и воркеры. Страница задания показывает
прогресс, кнопку отмены и WF-отчёт: IS vs OOS по каждому окну, агрегат OOS и поправку на
число испытаний.

Paper: **Paper** (`/paper`) — счёт на 100 000 USD на реальных данных. Ордер проходит
риск-проверки до исполнения; блокировка видна как rejected-ордер с причиной, а правки
лимитов (только admin) попадают в audit log.

Без интернета работает демо-режим (SPEC §14.1): `python -m scripts.seed_demo_data --days 180`.
Демо-данные помечены `is_delayed=true` и никогда не перезаписывают реальные.

## Как это устроено

```
Провайдеры                    Хранилище                         Процессы
MOEX ISS ─┐
Yahoo ────┤→ bronze: provider/instrument/timeframe/year/month/part-*.parquet (immutable)
Binance ──┤       ↓ merge по приоритету, source, filled_from_fallback
MT5-мост ─┘→ silver: instrument/timeframe/year/month/part-0.parquet (atomic replace)
                  ↓ read-only
              DuckDB (one connection per process, UTC) ──▶ FastAPI /api/v1 ──▶ React

Скринер: latest_bars_many (один запрос) → 5 стратегий на инструмент → signals + cooldown → notifier
```

- **Данные:** цепочка источников (профиль класса → переопределение по инструменту → резерв),
  провенанс в каждой строке silver, `% пропущенных баров`.
- **Сигналы:** 14 индикаторов FR-4, пять стратегий с ATR-стоп/тейк и `reasons[]` из конкретных
  чисел; скринер за один проход обходит весь юниверс (129 инструментов × 5 стратегий ≈ 1.3 с,
  1000 × 5 ≈ 6.5 с — бюджет FR-4 десять секунд).
- **Paper + риск:** виртуальный счёт в минорных единицах, исполнение по последнему закрытому
  бару с комиссией, обязательный `RiskEngine` до записи ордера (архитектурный тест), лимиты
  в БД, UI и audit log. Paper не имеет брокерского адаптера — реальные запросы невозможны.
- **Оптимизация:** окна IS/OOS, grid/random/Optuna (TPE на каждое окно), процессы-воркеры,
  прогресс в SQLite и отмена между чанками; в отчёте — IS vs OOS, агрегат OOS и поправка на
  число испытаний.
- **Бэктест:** сигналы считаются векторно один раз на инструмент (`sdk`, polars), затем
  bar-driven event loop исполняет `Order/Fill`: сигнал на закрытии → вход на следующем открытии
  (без look-ahead), стоп/тейк внутри бара с гэпом, частичные исполнения по объёму,
  комиссия/спред/проскальзывание. Год M1 — 4.5 с; отчёт: эквити и просадка, 13 метрик, сделки,
  CSV, сравнение. Повторный прогон даёт тот же `result_hash` (бит-в-бит).
- **Идемпотентность:** повторный прогон не дублирует сигнал, пока он моложе окна кулдауна.
- **Уведомления:** Telegram-канал включается флагом и ключами; по умолчанию — заглушка
  (`channel=stub`), которая логирует точный текст сообщения.
- Решения и причины: [ADR-001](docs/adr/ADR-001-stack.md), [ADR-002](docs/adr/ADR-002-storage.md),
  [ADR-003](docs/adr/ADR-003-market-data.md), [ADR-004](docs/adr/ADR-004-signals.md).

### API (M0 + M1 + M2)

| Метод | Путь | Доступ | Назначение |
|---|---|---|---|
| GET | `/healthz` | без auth | процесс жив |
| GET | `/readyz` | без auth | БД + миграции + heartbeat worker-а |
| POST | `/api/v1/auth/login` | без auth | e-mail + пароль → JWT |
| GET | `/api/v1/auth/me` | JWT | текущий пользователь |
| GET | `/api/v1/status` | JWT | статус процессов |
| WS | `/ws/status` | JWT в первом кадре | статус каждые 2 с |
| GET | `/api/v1/providers` | JWT | реестр провайдеров и матрица возможностей |
| GET | `/api/v1/instruments?timeframe=1h` | JWT | инструменты: источники, глубина, пропуски |
| GET | `/api/v1/instruments/{id}` | JWT | карточка инструмента |
| GET | `/api/v1/instruments/{id}/bars` | JWT | бары из silver + индикаторы |
| POST | `/api/v1/instruments/{id}/sync` | admin | загрузка истории по цепочке источников |
| GET | `/api/v1/strategies` | JWT | активные стратегии и их параметры |
| POST | `/api/v1/screener/run` | admin | один проход скринера по юниверсу |
| GET | `/api/v1/signals` | JWT | журнал сигналов (фильтры: status, strategy_id, instrument_id) |
| POST | `/api/v1/signals/{id}/acknowledge` | admin | ручное подтверждение сигнала |
| GET | `/api/v1/notifications/status` | JWT | активный канал уведомлений |
| POST | `/api/v1/backtests` | admin | запустить бэктест (стратегия, инструмент, период, издержки) |
| GET | `/api/v1/backtests` | JWT | история прогонов |
| GET | `/api/v1/backtests/compare?ids=1,2` | JWT | сравнение метрик нескольких прогонов |
| GET | `/api/v1/backtests/{id}` | JWT | отчёт: метрики, эквити, сделки, филлы |
| GET | `/api/v1/backtests/{id}/export.csv` | JWT | сделки в CSV |
| POST | `/api/v1/optimizations` | admin | walk-forward оптимизация (202 + `job_id`) |
| GET | `/api/v1/optimizations` | JWT | история заданий и прогресс |
| GET | `/api/v1/optimizations/{id}` | JWT | статус, прогресс, лучшие параметры |
| GET | `/api/v1/optimizations/{id}/report` | JWT | WF-отчёт IS/OOS и multiple testing |
| POST | `/api/v1/optimizations/{id}/cancel` | JWT | отмена между чанками |
| GET | `/api/v1/optimizations/{id}/export.csv` | JWT | все попытки в CSV |
| GET | `/api/v1/paper/account` | JWT | кэш, эквити, дневной/реализованный P&L |
| GET | `/api/v1/paper/positions` | JWT | позиции с mark price |
| GET | `/api/v1/paper/orders` | JWT | история ордеров, включая rejected с причиной |
| POST | `/api/v1/paper/orders` | trader/admin | ордер через риск-движок (409 при блокировке) |
| GET | `/api/v1/risk/limits` | JWT | действующие глобальные лимиты |
| PUT | `/api/v1/risk/limits` | admin | изменить лимиты (audit log) |

## Проверки

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest                 # тесты, включая бенчмарки DuckDB и скринера
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy                   # strict

cd frontend
npm run typecheck
npm run build
cd ..

# при запущенном стеке — сквозная проверка (health, auth, WS, данные, стратегии, сигналы):
python -m scripts.smoke --base-url http://127.0.0.1:5173

# отдельно: 200 инструментов × 500 баров для DuckDB (SPEC §13) и 1000 для скринера (FR-4):
python -m scripts.bench_duckdb --instruments 200 --bars 500
```

## Структура репозитория

```
quantdesk/
├─ run_dev.ps1              # api + worker + mt5_bridge + vite
├─ requirements*.txt        # python-зависимости (обоснование — ADR-001)
├─ pyproject.toml           # ruff + mypy + pytest
├─ data/                    # git-ignored: quantdesk.db, huey.db, bronze/, silver/
├─ logs/                    # git-ignored: app.log, worker.log, *.err.log
├─ docs/{adr/, runbooks/}   # решения и runbook; SPEC.md лежит в корне
├─ backend/
│  ├─ app/api/              # роутеры, схемы, зависимости
│  ├─ app/core/             # настройки, безопасность, логи, время
│  ├─ app/data/             # Parquet-store, DuckDB, провайдеры, агрегация, валидация
│  ├─ app/models/           # market.py, signals.py
│  ├─ app/repositories/     # SQL только здесь (instruments, signals, strategies, ...)
│  ├─ app/services/         # market data, indicators, strategies/, screener, notifications
│  ├─ migrations/           # 0001 схема … 0004 сигналы и стратегии
│  └─ tests/{unit/, integration/, fixtures/providers/}
├─ engine/                  # event-driven ядро: events, costs, broker, portfolio, metrics,
│                           # backtest, optimization, risk
├─ mt5_bridge/              # отдельный процесс MT5: `python -m mt5_bridge`
├─ worker/                  # huey consumer + heartbeat
├─ frontend/src/{pages/, components/, api/, hooks/, i18n/, lib/}
├─ sdk/                     # контракт стратегий, индикаторы, 5 стратегий, search spaces
└─ scripts/{discover_universe.py, ingest_universe.py, seed_demo_data.py,
            bench_duckdb.py, smoke.py, backup.ps1, vacuum.py}
```

## Что уже работает и чего ещё нет

Работает: миграции; auth; healthcheck; WS-статус; данные (4 адаптера, bronze/silver, DuckDB,
реестр источников и резерв, история, графики, 14 индикаторов); стратегии и скринер; журнал
сигналов с подтверждением; бэктест с отчётом, историей, сравнением и CSV; заглушка Telegram;
демо-режим; бенчмарки; CI.

Не сделано (за пределами M5): live-исполнение и переход paper → live (M6), шорты и
лимитные ордера в paper/бэктесте, очередь huey для оптимизации (перезапуск API теряет
задание), per-strategy лимиты и `flatten`, e2e-тесты. Полный список — в
[`PROGRESS.md`](PROGRESS.md).

## Документация

| Файл | Что внутри |
|---|---|
| [`SPEC.md`](SPEC.md) | полная спецификация проекта |
| [`AGENTS.md`](AGENTS.md) | правила работы над проектом |
| [`PROGRESS.md`](PROGRESS.md) | что сделано, что сломано, что дальше |
| [`docs/adr/`](docs/adr/) | ADR-001 стек, ADR-002 хранение, ADR-003 данные, ADR-004 сигналы, ADR-005 бэктест, ADR-006 SDK и векторные сигналы, ADR-007 оптимизация,
ADR-008 paper и риск, ADR-009 брокеры РФ и US-данные, ADR-010 Bybit в ядре M6 |
| [`docs/runbooks/dev.md`](docs/runbooks/dev.md) | запуск, тесты, типовые проблемы |
