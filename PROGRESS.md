# PROGRESS — состояние проекта

> Обновляется в конце каждой сессии. Читается в начале каждой сессии.
> Формат: только факты. «Сделано» — то, что реально работает и проверено.

## Сейчас

- **Этап:** M7 закрыт с исключениями (ADR-015); M6.1 — T-Bank готов, ALOR ждёт client_id
- **Последняя сессия:** 2026-12-01

## Сделано

### 1. Event-driven ядро (`engine/`)

| Модуль | Что внутри |
|---|---|
| `events.py` | `BarEvent`, `OrderEvent`, `FillEvent`; `EventQueue` с детерминированным ключом `(ts, kind, sequence)` |
| `costs.py` | комиссия в б.п. (+ минимум), половина спреда на сторону, проскальзывание всегда против сделки |
| `portfolio.py` | кэш, позиции, реализованный P&L, сделки; деньги — float в аналитическом слое |
| `broker.py` | market-ордера, вход на следующем открытии, стоп/тейк внутри бара с гэпами, частичное исполнение по `bar.volume × participation` (IOC) |
| `metrics.py` | 13+ метрик на дневной эквити, max DD и его длительность/восстановление, гистограмма P&L |
| `backtest.py` | движок: таймлайн `(ts, instrument_id)`, векторные сигналы на инструмент, сайзинг, отчёт, `result_hash` |

Ключевые инварианты: сигнал на закрытии бара → исполнение на открытии следующего (нет look-ahead);
стоп при гэпе исполняется по худшей из цен (`min(open, stop)`); повторный прогон даёт тот же
`result_hash`; pending-ордер без следующего бара отменяется.

### 2. Отчёт, история, сравнение

- `runs` заполняется на каждый прогон: `params`, `period_start/end`, `status`, `metrics`,
  `report_path`, `started_at/finished_at`.
- Отчёт — `data/reports/backtest-<id>.json`: конфиг, метрики, эквити (по баровым точкам),
  просадка (считается в UI), сделки, филлы, гистограмма P&L, `result_hash`, длительность.
- API: `POST /backtests`, `GET /backtests`, `GET /backtests/compare?ids=`, `GET /backtests/{id}`,
  `GET /backtests/{id}/export.csv` (сделки, CSV).
- UI `/backtests`: форма (стратегия, инструмент, ТФ, период, капитал, комиссия/спред/проскальзывание),
  список прогонов, сравнение двух отмеченных. `/backtests/{id}`: 12 метрик, график эквити + просадки
  (lightweight-charts, две панели), таблица сделок, кнопка CSV.

### 3. Переиспользование стратегий

Бэктест принимает те же объекты `BaseStrategy`, что и скринер (M2): одна логика, один источник
правды. Контракт выделен протоколом `StrategyLike`; вынос в `sdk/` — задача M4/M7 (ADR-005).

### 4. Тесты и проверки

- `pytest`: **303 passed**, покрытие строк **90%**; 26 новых тестов M3: 14 на ядро (next-open,
  take/stop с гэпом, частичное исполнение, max holding, издержки, sell-игнор, метрики, очередь,
  воспроизводимость, скорость 3000 баров) + 12 интеграционных на API (отчёт, история, сравнение,
  CSV, 400/404/401, OpenAPI).
- `ruff check` / `ruff format --check` — чисто; `mypy` strict — 117 файлов, 0 ошибок.
- `scripts/smoke.py` дополнен проверкой истории бэктестов.

### DoD M3 — факты приёмки

| Критерий | Как проверено | Результат |
|---|---|---|
| Воспроизводимый бэктест | повторный прогон того же запроса | `result_hash` совпадает (в тесте и на живых данных); отчёт `backtest-6.json` — 333 точки эквити, 2 сделки, 4 филла |
| Эквити | отчёт + график в UI | 719 точек эквити для 1h-прогона BTCUSDT, просадка на второй панели |
| Сделки | отчёт + CSV | 5 сделок в живом прогоне, CSV с заголовком и 5 строками |
| История и сравнение | `GET /backtests`, `compare?ids=` | 7 прогонов в БД, сравнение двух метрик работает |

Живые прогоны (реальные данные, издержки 5/2/1 б.п.):

```
BTCUSDT 1d ema_cross    333 бара  2 сделки  +2.10%  DD 15.20%  Sharpe 0.19  PF 1.31   8.2 мс
BTCUSDT 1d macd_trend   333 бара  5 сделок -17.09%  DD 33.18%  Sharpe -0.42 PF 0.60   6.3 мс
SBER    1h ema_cross    442 бара  5 сделок  -3.29%  DD  4.24%  Sharpe -4.71 PF 0.00   6.4 мс
SBER    1h bollinger    442 бара  8 сделок  -4.46%  DD  4.46%  Sharpe -5.16 PF 0.26   8.6 мс
AAPL    1d donchian     250 баров 4 сделки  +9.50%  DD 14.78%  Sharpe 0.59  PF 1.98   6.5 мс
```

### Как проверено (факты)

```
pytest                                    561 passed (coverage 90%)
ruff check / format                       clean, 211 files; frontend: Playwright config + e2e
mypy strict                               146 files, 0 errors
npm run typecheck / build                 bundle 563 KB (~180 KB gzip)
scripts.smoke                             29 проверок, включая историю бэктестов
POST /backtests (через Vite)              719 баров, 5 сделок, +0.79%, DD 5.59%, 826 мс
GET /backtests/{id}                       719 точек эквити, 5 сделок, 10 филлов, гистограмма
CSV                                       text/csv, 5 строк + заголовок
сравнение                                 2 прогона, метрики рядом
рестарт                                   прогоны и отчёты на диске, 20 файлов в data/reports
год M1 (525 600 баров, EMA)                сигналы 0.9 с (< 5 с), event-driven 4.5 с (< 60 с)
реальные прогоны после рефактора          6–9 мс вместо ~280 мс, хеш воспроизводится
оптимизация: 600 random, 4 воркера        551 валидная попытка за 3.7 с, прогресс 100%
WF BTCUSDT 1d (200/100 дней)              IS Sharpe 2.11 → OOS 1.79 (1 окно)
отмена оптимизации                        cancelled на 2.84%, частичные trials сохранены
Telegram                                  канал telegram, sendMessage ok (бот @aiclops_bot)
paper buy 10 SBER @286.75                 filled, кэш 97 131.07, комиссия 1.43
paper при max_order_notional=0            HTTP 409, rejected-ордер и причина сохранены
risk/paper branch coverage                engine/risk 100%, services/paper 100%
```

### 7. M4.0 — подготовка к оптимизации (ADR-006)

- **Векторный слой сигналов:** стратегии отдают `prepare()`/`signals()` (polars) и
  `evaluate()` для скринера; бэктест считает сигналы один раз на инструмент, event loop только
  исполняет филлы. AC FR-5 закрыт: год M1 — 4.5 с event-driven и 0.9 с на векторный расчёт
  (бюджеты 60 с и 5 с).
- **SDK:** `Timeframe`, `SignalSide`, `StrategySignal`, индикаторы, `BaseStrategy` и пять
  стратегий перенесены в `sdk/`; backend реэкспортирует типы; тест `test_sdk_boundary` запрещает
  импорт `app.*` из SDK.
- **p95 списка инструментов:** TTL-кэш 5 с + инвалидация на `sync`; тест «прямой write не виден
  до инвалидации, после — виден».
- **Границы M4 и открытые вопросы** зафиксированы в ADR-006: шорты/лимитные ордера/свопы —
  M5; MOEX — только TQBR. Брокеры РФ и отказ от платного US real-time уточнены в ADR-009
  (2026-12-02): T-Bank и ALOR зарегистрированы, оба входят в M6.1.

### 8. M4 — walk-forward оптимизация (ADR-007)

- **Движок:** `engine/optimization.py` — rolling/anchored окна IS/OOS, objectives, агрегат OOS,
  поправка на множественное тестирование (`sqrt(2 ln N)`, Bonferroni, IS−OOS gap).
- **Сэмплеры:** grid (лимит 5000), seeded random, Optuna TPE (свой study на окно, ask/tell
  батчами). Невалидные комбинации отбрасываются; OOS-кандидат обязан вмещаться в историю по
  `required_bars` **своих** параметров, иначе окно пропускается (а не показывает фальшивый ноль).
- **Параллелизм:** `ProcessPoolExecutor` до 8 процессов; каждая попытка сама читает silver;
  отмена — флаг в БД, проверяется между чанками размера `workers`.
- **Хранение:** миграция `0005` — `optimization_jobs` + `optimization_trials` (каждая попытка:
  окно, параметры, IS-метрики; отдельная строка OOS лучшего); отчёт
  `data/reports/optimization-<id>.json`, CSV всех попыток.
- **API:** POST (202 + job_id), список, статус с прогрессом, отчёт, отмена, CSV.
- **UI:** `/optimizations` — форма (сэмплер, испытания, окна, воркеры), список с прогрессом;
  `/optimizations/{id}` — прогресс/отмена, WF-отчёт по окнам IS/OOS, агрегат, multiple testing.

**DoD M4 — факты:** WF-отчёт с IS/OOS получен на реальных данных: 600 random-кандидатов на
4 процессах → 551 валидная попытка за 3.7 с; окно BTCUSDT 1d 200/100 дней дало IS Sharpe 2.11 →
OOS 1.79; отмена отработала на 2.84 % с сохранением частичных trials; Optuna-задание завершилось
`done`; CSV содержит все попытки.

### 9. M5 — paper-счёт и риск-движок (ADR-008)

- **Схема:** миграция `0006` — денежные поля счёта (`initial_balance_minor`, `cash_minor`,
  `day_start_equity_minor/date`), таблица `risk_limits`, paper-счёт на 100 000 USD и дефолтные
  глобальные лимиты.
- **Риск-движок** (`engine/risk.py`): дневной убыток, max открытых позиций, notional ордера и
  позиции, gross exposure, leverage, риск на сделку по стопу; действия `reject`/`reduce_size`.
  Каждая проверка — с limit/actual/action/reason.
- **Paper-сервис** (`app/services/paper.py`): единственный путь к филлам; исполнение по последнему
  закрытому бару с комиссией 5 б.п., long-only, деньги в минорных единицах, реализованный P&L,
  day-start эквити, audit log. Брокерских адаптеров в пути нет — реальные запросы невозможны.
- **API/UI:** `/paper/account|positions|orders`, `POST /paper/orders` (409 при блокировке),
  `GET/PUT /risk/limits`; страница `/paper` — счёт, позиции, форма ордера, история, редактор
  лимитов (admin).
- **Архитектурный тест:** `engine.risk` импортируется только из paper-сервиса, а вызов
  `evaluate` стоит в исходнике до создания ордера и филла.

**DoD M5 — факты:** лимит блокирует ордер (живой прогон: `max_order_notional=0` → HTTP 409,
`rejected`-ордер с причиной, audit-запись); paper не отправляет реальных запросов (в пути ордера
нет ни одного брокерского адаптера, `live_trading_enabled=false`); 100 % покрытия ветвей для
`engine/risk.py` и `app/services/paper.py`.

### 10. M6 core — контракт исполнения и Bybit testnet (ADR-011, закрыт)

- **`engine/execution.py`:** протокол `ExecutionBroker` (`health`, `get_balance`, `get_positions`,
  `get_price`, `place_order`, `cancel_order`, `get_order`, `get_open_orders`) и типы
  `OrderIntent/BrokerOrder/BrokerPosition/BrokerBalance`; ошибки `BrokerAuthError`,
  `BrokerUnavailableError`.
- **`engine/orders.py`:** машина состояний NEW→…→FILLED/CANCELED/REJECTED/EXPIRED, маппинг
  Bybit-статусов, `OrderTracker` с запретом регрессий.
- **`brokers/bybit.py`:** Bybit v5 REST, HMAC-подпись, testnet/mainnet, `spot|linear`, маппинг
  `retCode` в типизированные ошибки, `get_price` через tickers; секреты не логируются.
- **`app/services/live.py`:** master-флаг, preflight → arm → enable (фраза `ENABLE LIVE`),
  in-memory состояние (рестарт выключает live), риск-движок перед брокером, kill switch (отмена
  открытых ордеров + disarm), balance/positions/open orders.
- **API:** `/live/status|preflight|arm|enable|disable|kill-switch|reconcile|balance|positions|orders`.
- **UI `/live`:** статус и бейджи `live`/`testnet|mainnet`/`degraded`, трёхшаговый визард
  включения, форма ордера (только при enabled), позиции/открытые ордера, кнопки reconcile,
  kill switch и disable.
- **Реконсиляция:** preflight и enable автоматически сверяют открытые live-ордера; результат
  preflight возвращает `reconciliation`.
- **Kill switch + flatten:** `POST /live/kill-switch?flatten=true` отменяет ордера и продаёт
  spot-остатки (кроме USDT/USDC), результат `flattened/flatten_failed`; UI-кнопка вызывает
  flatten-вариант.
- **WebSocket `brokers/bybit_ws.py`:** приватный стрим `order`/`execution`, auth
  `HMAC(secret, "GET/realtime"+expires)`, ping каждые 20 с, reconnect с backoff; стартует при
  enable и останавливается при disable/kill switch. `order` обновляет статус в `orders`,
  `execution` пишет филлы (миграция 0008: `fills.exec_id` + unique index, дедуп при реконнекте).
- **Тесты:** 430 passed; включая WS-подпись/диспетчер, T-Bank REST/лоты/идемпотентность,
backup/restore round-trip.

**Testnet-смоук (2026-12-04):** FUND → UNIFIED переведено 1000 USDT; equity ≈ 998.2.
`preflight → arm → enable` — ok; limit buy `BTCUSDT 0.001 @ 25000` создан
(`orderId 2362643068550998272`), статус `New`; `reconcile` — `checked=1, updated=0,
missing=[]`; `cancel` → `Cancelled`, открытых ордеров 0; `disable` → live выключен.
Найден и исправлен баг: USDT учитывался как spot-позиция и раздувал gross exposure
(риск-движок блокировал любой ордер); стейблкоины исключены из позиций.
- **Тесты:** 398 passed; машина состояний, подпись/ответы Bybit на MockTransport, сервис live
  (включение, риск-блок, kill switch), API-гейты. Архитектурный тест расширен на live-сервис.

**Проверено на реальной сети:** `api-testnet.bybit.com` доступен; `/v5/market/time` → `retCode 0`;
`instruments-info` отдаёт BTCUSDT для `spot` и `linear`.

**Ключи:** в `.env` теперь testnet-ключи; testnet read-only и ордерный смоук проходят.
Mainnet-ключи не используются, ордера на mainnet не отправлялись.

### 11. M6.1 — T-Bank sandbox (ADR-012)

- **`brokers/tbank.py`:** REST-фасад Invest API, Bearer-токен, sandbox/prod, `ExecutionBroker`
  (balance, positions, price, place/cancel/get/open orders), лоты↔штуки, статусы, идемпотентность
  через `orderRequestId`.
- **Выбор брокера:** `QUANTDESK_LIVE_BROKER=bybit|tbank`; live-сервис и UI работают с обоими,
  `environment` показывает `sandbox`/`testnet`.
- **TLS:** `QUANTDESK_TBANK_VERIFY_TLS=false` — escape hatch для корпоративного MITM (в `.env`
  включён; в `.env.example` — `true`).
- **Смоук песочницы:** счёт создан и пополнен на 100 000 ₽; SBER 283.16; лимитный buy 1 шт. →
  `submitted`; `reconcile` → `missing=[]`; `cancel` → `canceled`; `disable` ok.
- **Осталось по M6.1:** ALOR-адаптер и OAuth-refresh — нужен `client_id`; T-Bank-стрим не делали
  (реконсиляция/поллинг достаточно для sandbox).

### 12. M7 — backup / verify / restore (ADR-013)

- **`scripts/backup.py`:** `create` (VACUUM INTO + копия bronze/silver + manifest.json с sha256),
  `verify` (integrity_check, сверка миграций и чексумм), `restore` (с `--force`), `list`.
- **Формат:** `backups/<yyyyMMdd-HHmmss>/{quantdesk.db,bronze/,silver/,manifest.json}`.
- **Защита:** восстановление не перезаписывает живую БД без `--force`; битый снапшот отклоняется.
- **Тесты:** round-trip create→verify→restore, отказ от перезаписи, детект порчи, дубликат метки.
- **MT5-символы:** добавлены mt5_symbol_prefix/suffix; USDCAD → USDCADrfd (брокерский суффикс,
  идемпотентно). Терминал найден: MetaQuotes-Demo, USDCAD без суффикса, счёт 100 000 USD;
  пакет MetaTrader5 установлен в системном Python, но не в .venv — для запуска моста нужен venv-пакет.
- **Метрики:** /metrics в формате Prometheus без внешней зависимости; счётчики
  quantdesk_http_requests_total, гистограмма quantdesk_http_request_duration_seconds,
  middleware исключает /healthz, /readyz, /metrics; кардинальность ограничена route-шаблоном.
- **MT5-исполнение:** мост получил `/account`, `/positions`, `/quote`, `/order` (place/status/cancel), `/orders`; адаптер `brokers/mt5.py` реализует `ExecutionBroker` (объём в лотах,
  суффикс/префикс символа). Unit-тесты зелёные. Demo-смоук: терминал 100 000 USD, EURUSD
  1.08273, лимитный ордер отвергнут `retcode=10018` (market closed, выходные) — повторить в сессию.
  В live-сервис пока не включён: для FX нужен notional/contract size.
- **MCP-сервер:** `mcp_server/` (FastMCP, Streamable HTTP `/mcp`), авторизация `X-API-Key` +
  IP whitelist; **42 инструмента** (SPEC ≥40): данные, сигналы, бэктесты + сравнение/CSV,
  оптимизация, paper, риск-лимиты, live-гейт/kill switch, health/status. Деньги и лимиты —
  `dry_run=true` по умолчанию, исполнение только `confirm=true`. Документация `docs/MCP.md`.
  **AC проверен на живом API (2026-12-05):** 129 инструментов, 365 баров BTCUSDT,
  `run_backtest` (run 21, done, 2 сделки, +0.28%), отчёт — 333 точки эквити, хэш `6a3ae795c6b7`.
- **e2e Playwright:** `playwright.config.ts` + `e2e/critical-path.spec.ts` (логин → данные/график →
  скринер → бэктест → отчёт). **Пройден локально (Firefox, 5.3 с)** против `dist` + прокси API;
  Chromium в этой среде падает, поэтому конфиг переведён на Firefox.
- **Осталось в M7:** e2e закрыт (локально и в CI), IBKR снят с scope (ADR-022), Docker — STOP;
  MT5 — повторный demo-смоук в торговую сессию.

### 13. M7 — закрытие с исключениями (ADR-015)

- **Готово:** backup/verify/restore (ADR-013), `/metrics` + гистограммы, MCP 42 инструмента
  (AC «история → бэктест → отчёт» пройден на живом API), MT5-исполнение (код + unit-тесты).
- **Исключения:** e2e Playwright пройден локально и в CI; IBKR исключён из scope (ADR-022);
  MT5 demo-смоук не подтверждён (рынок закрыт); Docker — STOP.
- **Вывод:** M7 доказан по e2e; IBKR снят решением владельца; остаётся операционный MT5-смоук.

### 14. Подготовка — Huey для оптимизации (ADR-016)

- Общая очередь `app.core.queue` (SQLite Huey), задача `run_optimization_job` в воркере.
- API только ставит задачу: `OptimizationService.start` → `enqueue(job_id)`; в тестах — потоковый fallback.
- **Проверено вживую:** job 14 `202 queued` → воркер → `done`, progress 100%, 9 окон.
- Рестарт API не теряет очередь; stale-задача после падения воркера пока не восстанавливается (retries=0).

### 15. Подготовка — лимиты на уровне стратегии (ADR-017)

- `_risk_limits(strategy_id)` мержит global + strategy-переопределения; заявка со стратегией
  получает более строгий/мягкий лимит, остальные — глобальный.
- `PUT /risk/limits` принимает `scope`/`ref_id`; стратегический лимит создаётся upsert'ом,
  глобальный по-прежнему только обновляется. `GET` отдаёт `ref_id`.
- Тест: `max_order_notional=1` для `ema_cross` блокирует заявку стратегии, заявка без стратегии проходит.
- UI: таблица показывает scope и `ref_id`, редактор умеет добавлять лимит для выбранной стратегии; добавленные строки сохраняются кнопкой «Сохранить лимиты».

### 16. Подготовка — лимитные ордера в paper (ADR-018)

- `order_type=limit` + `limit_price`; риск считает notional по лимит-цене; немедленный филл при
  пересечении, иначе статус `pending`.
- `process_pending_orders()` исполняет пересечённые заявки и отклоняет невалидные;
  Huey periodic task раз в минуту + `POST /paper/process`.
- UI: тип заявки и лимит-цена в форме, `pending` в таблице.
- Тесты: pending → филл после движения цены, немедленный филл, отсутствие `limit_price`.

### 17. Подготовка — шорты в бэктесте (ADR-019)

- `BacktestConfig.allow_shorts` (default false), проброшен в API/UI; long-путь не изменён.
- Portfolio/broker sign-aware: 100% маржа, выручка в cash, equity минус обязательство;
  short-стоп по high, тейк по low, выход buy.
- Тест: SELL-сигнал + флаг → вход 100, тейк 80, `pnl=2000`, equity 12 000.
- **Не сделано:** live-шорты (брокеры) и borrow fee/ликвидация; paper и риск закрыты в ADR-020.

### 18. Подготовка — шорты в paper и риск-движке (ADR-020)

- `QUANTDESK_PAPER_ALLOW_SHORTS` (default false); риск принимает `allow_shorts`, делит заявку
  на closing (без лимитов) и opening (лимиты применяются к opening).
- Paper-позиции знаковые: SELL без позиции открывает шорт, BUY закрывает; кэш кредитуется/
  списывается, realized считается по знаку, комиссия на закрывающую и открывающую части.
- Тесты: шорт −10 и покрытие; SELL без флага блокируется.
- **Не сделано:** live-шорты (Bybit spot/T-Bank/MT5), borrow fee/ликвидация, UI-бейдж short.

### 19. Git + CI

- `git init`, initial commit `9810f03` (269 файлов); `.env`, `data/`, `logs/`, `.venv`,
  `node_modules`, e2e-артефакты исключены.
- CI (`.github/workflows/ci.yml`): Windows backend — ruff/format/mypy/pytest + import smoke
  (включая `mcp_server`), Ubuntu frontend — typecheck/build.
- `requirements.txt` дополнен `mcp`; `pytest` расширен до `<10`; `requirements-dev` ставит MCP.
- Локальные проверки: 439 passed, mypy 167, ruff чисто, frontend build; дерево чистое.
- Remote: `github.com/Akido22/QuantDesk`; первый CI-прогон **зелёный** (backend Windows +
  frontend Ubuntu), run #6.

### 20. Frontend unit-тесты

- Vitest 5 + jsdom + Testing Library; `src/test/setup.ts`, `vitest.config.ts`.
- 11 тестов: API-клиент (токен, JSON, ApiError, download), паритет ключей RU/EN,
  Badge tone/default.
- `npm run test:unit` добавлен в CI frontend job; локально запускался `vitest.mjs`.
- Backend 439 passed, frontend 11 passed, mypy 167, ruff чисто.

### 21. PDF-отчёт бэктеста

- `backend/app/services/backtest_pdf.py` (reportlab): заголовок, метрики, эквити-график,
  первые 50 сделок; чистый рендерер из dict отчёта.
- `GET /api/v1/backtests/{id}/export.pdf` → `application/pdf` + Content-Disposition.
- UI: кнопка «PDF-отчёт» рядом с CSV на странице отчёта.
- Тесты: unit-рендер (`%PDF`, размер) и API-экспорт; 441 passed, mypy 169, ruff чисто.

### 22. Наложение эквити в сравнении бэктестов

- `GET /backtests/compare/equity?ids=...` — до 5 серий `{run_id, strategy_key, equity}`.
- `ComparisonEquityChart` (lightweight-charts): нормализация каждой серии в % от первой точки.
- API-клиент/hook `useComparisonEquity`; график вставлен в блок сравнения `/backtests`.
- Тест API: два прогона → две непустые серии; 442 passed, mypy 169, ruff чисто, build зелёный.

### 23. MT5 в live: contract size и выбор брокера

- `QUANTDESK_LIVE_BROKER=mt5` → `Mt5Broker` через `mt5_bridge`; символы с prefix/suffix.
- `QUANTDESK_MT5_CONTRACT_SIZE` (default 100 000): объём MT5 в лотах переводится в единицы
  базового актива, поэтому риск/notional считаются корректно (50 000 EUR = 0.5 лота).
- `environment` для MT5 — `bridge`; UI показывает брокера `mt5`.
- Тест: 50 000 единиц → 0.5 лота в запросе и 50 000 в ответе; 443 passed, mypy 169.
- **Не проверено вживую:** demo-ордер при закрытом рынке (повторить в сессию).

### 24. Live-шорты (ADR-021)

- `QUANTDESK_LIVE_ALLOW_SHORTS` (default false); статус live отдаёт флаг.
- Live-риск получает знаковую `position_qty`; closing/opening делит risk-engine.
- Разрешено только на MT5 (`broker.name == mt5`); Bybit spot/T-Bank → `LiveTradingError`
  при попытке шорта, закрытие лонга работает.
- Тесты: MT5 SELL без позиции принят; Bybit SELL сверх лонга отклонён; 445 passed.
- **Не проверено вживую:** demo-ордер при закрытом рынке и реальный short на MT5.

### 25. E2E Playwright — пройден

- `frontend/e2e/critical-path.spec.ts`: логин → «Данные»/график → скринер → бэктест → отчёт.
- Конфиг переведён на **Firefox** (Chromium падает на HistoryService/access violation в этой среде),
  trace/screenshot выключены для экономии памяти.
- `scripts/e2e_serve.py` — статический `dist` + прокси `/api` на :8000, чтобы не запускать Vite.
- `npm run e2e`; локальный прогон: **1 passed (5.3 s)**.
- В CI e2e пока не добавлен (нужен Firefox + backend-стек); кандидат на отдельный job.

### 26. Упрощённый запуск

- `start.cmd` → `scripts/dev.py`: API + worker + UI одним процессом, без PowerShell.
- UI отдаётся из `frontend/dist` через `scripts/e2e_serve.py` (прокси `/api`), Vite — только
  если `dist` отсутствует.
- Логи `logs/dev-*.log`, Ctrl+C гасит детей; проверено: `/healthz` 200, `/login` 200.
- Для машин с SRP: первый `run_dev.ps1` нужен только для `.venv`/`node_modules`.

### 27. GitHub remote и первый зелёный CI

- Remote: `https://github.com/Akido22/QuantDesk`, ветка `main`, push выполнен.
- CI run #6: **success** — backend (ruff, format, mypy, 445 pytest, import smoke) и frontend
  (typecheck, 11 unit, build).
- По пути исправлено: `.gitignore` `data/` скрывал пакет `backend/app/data` (14 файлов не были
  в git) → шаблоны `/data/`, `/logs/`, `/backups/`; ruff format; pin pytest/ruff/mypy;
  фильтр DeprecationWarning от opentelemetry (FastAPI).
- CI-шаги mypy/pytest печатают ошибки аннотациями — быстрее диагностировать.
- **E2E в CI:** отдельный job зелёный; репозиторий публичный — при желании сделать private.

### 28. E2E в CI

- Отдельный job `e2e (Playwright Firefox)` на ubuntu: Python 3.12 + Node 22, seed demo-баров,
  Firefox, сборка `dist`, API на :8000, статический UI на :5173, `npm run e2e`.
- Артефакты `frontend/test-results/`, `api.log`, `ui.log` загружаются при падении.
- CI run #7 (commit `d193ed3`): backend, frontend и e2e — **все success**.

### 29. T-Bank как основной источник данных RU-акций (ADR-023)

- Новый провайдер `tbank`: `InstrumentsService/Shares` (ticker → FIGI) и
  `MarketDataService/GetCandles` с пагинацией; 9 таймфреймов.
- Миграция `0009_tbank_market_data`: все `MOEX:*` получают source `tbank` (priority 5,
  primary), MOEX ISS — fallback; без токена цепочка автоматически идёт на MOEX.
- Live: SBER 1h за 30 дней — **577 баров через tbank**, fallback не понадобился.
- Alfa не подключаем: официального стабильного API нет, web-эндпоинты не используем.
- Тесты: полный CI-прогон **446 passed**, e2e и frontend зелёные (run 47510354112).

### 30. MT5 demo-смоук и корректное закрытие (ADR-024)

- Demo MetaQuotes-Demo, USD 100 000, EURUSD; счёт hedging (`margin_mode=2`).
- Открытие 0.01 лота: ticket `11748795619`, цена 1.08174; закрытие через новый
  `POST /close` → `retcode=10009`, позиций нет.
- Исправлено: filling mode выбирается из `symbol_info.filling_mode` (IOC не поддерживался);
  `close_position` по тикету; `kill_switch(flatten)` больше не открывает встречную позицию.
- Тест `test_close_position_sends_the_ticket`; targeted 18 passed, mypy 173.
- **Не проверено:** частичное закрытие, SL/TP, mass-close; мост не входит в `start.cmd`.

### 31. MT5-мост в автозапуске

- start.cmd / scripts/dev.py поднимает API, worker, UI и MT5-мост, если найден
  	erminal64.exe и пакет MetaTrader5.
- Флаги: --mt5 — запустить принудительно, --no-mt5 — не запускать.
- Проверено: /healthz 6600 → 200, 8000 → 200, /login 5173 → 200.

### 32. Конструктор стратегий — этап 1 (ADR-025)

- Каталог `sdk/indicator_catalog.py`: MACD, Alligator, RSI, EMA, SMA, Bollinger, ADX
  с параметрами, условиями и warmup.
- Alligator: SMMA медианной цены 13/8/5, сдвиги 8/5/3, без lookahead.
- `sdk/composite.py`: правила как данные, M-of-N, конфликты, ATR-стоп/тейк.
- 8 unit-тестов; ruff/mypy чисто.
- **Дальше:** этап 2 — таблица `strategy_definitions`, API CRUD + scan.

### 33. Конструктор стратегий — этап 2 (ADR-026)

- Миграция `0010_strategy_definitions`: правила JSON, режим, min_matches,
  direction, provider, status.
- `/api/v1/strategies/definitions` CRUD + `POST /{id}/scan`.
- Валидация: ≥2 правила, min_matches, инструмент, провайдер; дубль имени → 400.
- Scan читает silver через `MarketDataService.bars`, возвращает решение и ATR-цели.
- 459 passed, ruff/mypy чисто; **дальше:** этап 3 — вкладка и форма.

### 34. Конструктор стратегий — этап 3 (ADR-027)

- Вкладка `/strategies` и пункт навигации.
- `GET /api/v1/indicators` — каталог для динамической формы.
- Форма: инструмент, ТФ, режим, направление, min_matches, 2–6 правил.
- Список карточек, Scan с причинами/entry-stop-take, Delete.
- typecheck/build/Vitest 11 зелёные; 460 passed, ruff/mypy чисто.
- **Дальше:** этап 4 — paper/live-исполнение и история.

### 35. Конструктор стратегий — этап 4 (ADR-028)

- Миграция `0011_strategy_definition_signals`: paper/live/rejected, order_ref, message.
- `POST /{id}/execute` с обязательным `confirm=true`; signal-режим запрещён.
- Paper — через `PaperTradingService`; live — через `LiveTradingService` (enable/arm).
- Live-символ: source активного брокера → MT5 → префикс без `=X`.
- UI: qty, кнопки «В paper»/«В live», подтверждение, история на карточке.
- 463 passed, ruff/mypy, frontend typecheck/build/11 unit.

### 36. Версия 0.2.0 — конструктор стратегий

- `pyproject.toml`, `frontend/package.json`/lock, `sdk.__version__`, `mt5_bridge` и
  `Settings.version` переведены на **0.2.0**.
- Это milestone: универсальный конструктор (каталог → API → UI → paper/live-история).
- Тесты версии обновлены; frontend typecheck/build зелёные.

### 37. Watchdog для dev-стека

- Инцидент 2026-12-07: API-процесс завершился в 14:16 без traceback; worker жил до 16:34.
  UI показывал unknown/ошибки данных, потому что API был недоступен.
- `scripts/dev.py` теперь перезапускает упавшие сервисы с backoff 2–30 с и пишет код/uptime
  в консоль и `logs/dev-*.log` (append, история не теряется).
- Проверено: API pid 5008 убит → автоматически поднят pid 13456, `/healthz` 200.
- **Ограничение:** если закрыть консоль launcher, процессы завершатся; нужен фоновый режим/планировщик.

### 38. 15m-данные и закрытые бары в scan

- `YF:EURUSD=X` 15m: залито **1959 баров** через MT5 (30 дней).
- Ошибка `no bars` была двумя причинами: не было 15m-партиции и MT5 отдаёт последний
  незакрытый бар, из-за чего `evaluate_composite` отбрасывал весь набор.
- Scan теперь фильтрует `is_closed`, поэтому использует последние закрытые бары.
- После фикса: scan strategy 1 → 200, `bars=499`, `rule_sides=[1,0]`, сигнала нет
  (совпало одно правило из двух — это корректно, не ошибка).
- Тест дополнен незакрытым баром; 463 passed.

### 39. Автообновление рыночных данных

- «Платформа упала» 2026-12-08 оказалось не падением: API/worker живы (uptime ~3 ч),
  но данные были статичны — автоингеста не было, только ручной `ingest_universe`.
- В worker добавлена periodic-задача `refresh_market_data` каждые 30 минут:
  обновляет только **существующие** 15m/1h партиции за последние 2 дня.
- Настройки: `QUANTDESK_MARKET_REFRESH_ENABLED` (default true), `..._DAYS` (2).
- Ручной прогон: 130 партиций synced, 0 failed; EURUSD 15m свежие до 06:45 UTC.
- Watchdog продолжает перезапускать упавшие API/worker/UI/MT5.

### 40. Refresh каждые 2 минуты

- `QUANTDESK_MARKET_REFRESH_MINUTES` (default 2, 1..60); crontab строится при старте worker.
- Lock `market:refresh` (TTL 10 мин) не даёт циклам накладываться.
- Проверено: worker PID 740, первый цикл — 130 партиций за **28 с**, data fresh.
- 5 минут — компромисс (≈26 запросов/мин); 2 минуты были агрессивны.

### 41. Авто-скринер сигналов

- Worker periodic `run_screener_auto` каждые 5 минут
  (`QUANTDESK_SCREENER_AUTO_ENABLED`, `..._MINUTES`).
- Прогоняет кодовые стратегии по всем инструментам, пишет signals, вызывает Telegram,
  соблюдает cooldown 12 ч; lock `screener:auto` исключает наложение.
- Первый авто-прогон 08.12 09:30 UTC: signals 61 → 65.
- Сигналы появляются в вкладке «Сигналы» с задержкой до 5 минут после закрытия бара.

### 42. Single-instance launcher

- Причина повторных «падений»: несколько `dev.py`/ярлыков запускали дубли API/worker,
  память заканчивалась, UI показывал unknown.
- `scripts/dev.py` берёт byte-range lock `logs/dev.lock`; второй launcher пишет
  «уже запущен» и выходит, не плодя worker.
- `scripts/dev_detach.py` запускает стек в detached-процессе, переживающем закрытие консоли.
- Проверено: один стек, `/healthz`/`/readyz` 200, worker один.

### 43. Realtime Binance (ADR-029)

- `RealtimeMarketStream`: combined WS `kline_15m|1h`, closed bars → silver append + WS broadcast.
- `ParquetStore.append_silver_bar`: merge месяца, dedupe по `ts`, атомарная замена.
- Frontend `useMarketStream`: инвалидирует bars/instrument при `bar`.
- Fallback: periodic refresh 5 мин; reconnect WS через 5 с; env=test не подключается.
- Проверено: `realtime binance connected`; 466 passed, typecheck/build.
- **Ограничение:** только Binance и 15m/1h.

### 44. Portfolio backtest: свои стратегии по инструментам (ADR-030)

- `BacktestEngine` принимает mapping `instrument_id -> strategy`;
  `BacktestConfig.position_size_pct_by_instrument` задаёт веса.
- API `/backtests` принимает `allocations`; отчёт — `strategy=portfolio` + список.
- Старый режим одной стратегии не изменён.
- Тест: SBER ema_cross + EURUSD rsi_reversion по 50% → 200; 467 passed.
- **Не сделано:** форма аллокаций в UI.

### 45. UI portfolio-аллокаций

- Backtests: режим «Одна стратегия» / «Портфель».
- В портфеле — строки инструмент + стратегия + вес (2..8), сумма ≤ 100%.
- Submit: `strategy_key=portfolio`, `allocations[]`; ошибки min/weight в UI.
- i18n RU/EN, typecheck/build/Vitest 11 зелёные; backend 467 passed.

### 46. Bybit data + realtime (ADR-031)

- `BybitProvider`: public spot klines, 1m–1M, primary crypto source.
- Migration 0012: bybit source для всех BINANCE:*, Binance — fallback.
- `BybitMarketStream`: WS spot klines 15m/1h, `confirm=true` → silver + WS bar.
- Config `QUANTDESK_REALTIME_PROVIDER` (default bybit); Binance остаётся опцией.
- Проверено: `realtime bybit connected`, 35 подписок, schema 0012; 470 passed.

### 47. ML pipeline (ADR-032)

- `sdk/ml.py`: 9 features, forward-return labels, numpy logistic, JSON artifact.
- `MlStrategy` (`ml`): latest model, threshold, ATR exits; quiet without model.
- API `POST /ml/train`, `GET /ml/model`; model в `data/models/latest.json`.
- Migration 0013 регистрирует `ml` в strategies.
- Auto-screener не запускает `ml` без явного выбора.
- Проверено: train SBER 535 rows, backtest `ml` 200, schema 0013; 476 passed.
- **Не сделано:** UI обучения, per-instrument registry, walk-forward.

### 48. UI ML-обучения

- Страница `/ml`: инструмент, timeframe, horizon, threshold; кнопка обучения.
- Карточка текущей модели: symbol/timeframe/horizon/rows/accuracy/precision/recall,
  trained_at, путь latest.json.
- TanStack Query `useMLModel`/`useTrainML`; после train инвалидируются model и strategies.
- i18n RU/EN, nav «ML»; typecheck/build/Vitest 11 зелёные.
- **Следующее:** registry моделей по инструментам.

### 49. Registry ML-моделей (ADR-033)

- Migration 0014 `ml_models`: active unique per (instrument, timeframe).
- `MLModelRepository`, API list/activate, отдельные файлы моделей.
- `registry.json` manifest; `MlStrategy` выбирает активную модель по instrument_id.
- UI `/ml`: таблица моделей + кнопка «Активировать».
- Проверено: activate переключает active; backend 477 passed, frontend build.
- **Ограничение:** авто-маршрутизация H1; удаление моделей нет.

### 50. ML registry: 4h/1d и удаление

- `infer_timeframe`: 1h/4h/1d по медианному интервалу; MlStrategy выбирает активную модель пары.
- Проверено: BTC 4h train 2186 rows, backtest 39 trades.
- `DELETE /ml/models/{id}`: удаляет строку и файл (path safety), обновляет manifest.
- UI: кнопка «Удалить» с подтверждением.
- 479 backend passed; frontend typecheck/build/Vitest.

### 51. MT5 realtime (ADR-034)

- `Mt5MarketStream`: polling bridge `/bars` каждые 10 с, только закрытые M15/H1.
- Config `MT5_REALTIME_ENABLED`, `MT5_REALTIME_SECONDS`; crypto+MT5 одновременно.
- `source=mt5`, append silver + WS `bar`; bridge offline → periodic refresh fallback.
- Проверено: `realtime mt5 polling`, 11 пар; bridge terminal_available=true.
- **Ограничение:** polling 10 с, нужен terminal64.

### 52. E2E/CI: portfolio + ML

- E2E features: портфельный бэктест с 2 аллокациями и ML-обучение + registry.
- Исправлена инициализация аллокаций при поздней загрузке инструментов.
- Локально: 3 e2e passed (API+UI без worker/realtime); backend 481; frontend 11.
- CI run 9920ab4: success.

### 53. ML cleanup + walk-forward (ADR-035)

- `sdk.ml.walk_forward`: expanding window, folds и aggregate metrics.
- API `POST /ml/walk-forward`; UI-карточка с таблицей фолдов.
- Удаление active авто-активирует предыдущую модель пары.
- `POST /ml/models/prune?keep=5`; UI «Очистить старые».
- Проверено: 3 окна, prune 3→1, auto-replacement; 485 passed.

### 54. Live readiness (ADR-036)

- GET /live/readiness: blockers (master/broker/health/funding/risk limits/backup) + warnings.
- Backup freshness 48h; UI Live карточка checklist.
- Runbook docs/LIVE_RUNBOOK.md; backup scripts/backup.py create.
- Проверено: without backup ready=false; после backup ready=true; 487 passed.

### 55. Версия 0.3.5

- Версия поднята во всех точках: `Settings.version`, `sdk.__version__`,
  `mt5_bridge`, `pyproject.toml`, `frontend/package.json` + lock.
- Включает Bybit data/realtime, MT5 realtime polling, ML registry (1h/4h/1d),
  walk-forward, portfolio allocations, live readiness и e2e ML/portfolio.
- Проверка: backend 487 passed; frontend typecheck/build/Vitest 11.

### 56. Telegram bot + timeout fix

- `scripts/telegram_bot.py`: long polling, `/status`, `/signals`, `/scan`, `/help`.
- Auth: только chat ID из `QUANTDESK_TELEGRAM_CHAT_ID`; без них процесс не стартует.
- `/scan` использует `ScreenerService` + lock `screener:auto` + disabled notifier.
- Notifier: timeout 3 с, 2 попытки, circuit breaker 3 ошибки / 60 с.
- Docs `docs/TELEGRAM.md`; tests +30.

### 57. Автоматические backup (ADR-038)

- Worker `periodic_backup`: `BACKUP_INTERVAL_HOURS` 1..24 (default 24), lock `backup:auto`.
- `BACKUP_KEEP` 1..90 (default 7); retention только после успешного backup.
- `BACKUP_ENABLED=true`; пути канонизируются, root внутри `data/` запрещён.
- Docs `docs/runbooks/dev.md`; tests +.

### 58. Live demo-soak + T-Bank readiness (ADR-037)

- `scripts/live_soak.py`: read-only `/live/status` + `/live/readiness`; `--reconcile` opt-in.
- T-Bank health: accounts exists/account_id match/5xx; `tbank_sandbox` warning.
- Runbook: production checklist, evidence, manual approval; no real orders.

### 59. Версия 0.3.6

- Версия поднята во всех точках после Priority 1 (Telegram, auto-backup, live soak).
- Backend 561 passed; frontend typecheck/build/Vitest 11.

### 60. Live smoke 2026-12-14

- MT5 terminal + bridge подняты: 	erminal_available=true, broker healthy.
- Backup обновлён; verify + restore в temp: integrity ok, 24 таблицы.
- Demo-soak 5 циклов: ok=true, equity 99999.97 USD, readiness ready=true.
- Risk limits: order 20k / position 50k / daily loss 2k / gross 100k / leverage 1 / risk 2%.
- **Telegram:** реальный send не прошёл — TCP timeout до pi.telegram.org:443
  (Google доступен); добавлены TELEGRAM_PROXY и TELEGRAM_API_BASE.
- **T-Bank:** токен есть, sandbox=true, ccount_id не задан; production не готов.

## В работе

- M7 закрыт; IBKR снят с scope (ADR-022), e2e пройден локально и в CI.
  Осталось: **MT5 demo-смоук** (рынок откроется в пн), **MOEX CA** (сертификат от IT),
  **решение по охвату MOEX**; ALOR — когда появится `client_id`; Docker — STOP.

## Сломано / известно

- **Шорты:** бэктест/paper — по флагу; live — только MT5 (ADR-021).
- **Только market-ордера**: лимитных/стоп-заявок нет; стоп/тейк — правила выхода движка, а не
  биржевые ордера.
- **Нет свопов/финансирования, ребалансировки и мульти-таймфреймов** в одном прогоне: каждая
  позиция независима, размер — доля свободного кэша на момент сигнала.
- **Выход только по стопу/тейку/`max_holding`**; выхода по противоположному сигналу нет.
- **Разная длина окна даёт разный прогрев индикаторов**: скринер (окно) и бэктест (вся история)
  могут отличаться на первых барах; сравнение корректно только на одинаковой истории (ADR-006).
- **API синхронный для бэктестов** (≤ 20 инструментов, ≤ 5 лет); оптимизация — фоновая, но
  живёт в потоке API: рестарт теряет незавершённое задание (перенос в huey — перед M6).
- **Сравнение в UI:** таблица метрик + наложение эквити (нормализовано в %); PDF-отчёт есть.
- **M4-ограничения:** grid ≤ 5000, воркеров ≤ 8, период ≤ 5 лет; Optuna без pruning;
  random-кандидаты общие для всех окон; эквити отдельных попыток не хранится (только метрики
  и CSV); multiple testing — оценка `sqrt(2 ln N)`, а не полноценный Deflated Sharpe.
- **M5-ограничения:** paper long-only; market-ордера, исполнение по последнему закрытому бару
  (не next-open); комиссия без спреда/проскальзывания; один счёт и одна позиция на инструмент;
  лимиты только глобальные, `flatten` не реализован; нет отмены ордеров и сброса счёта в UI;
  realized P&L не включает комиссию входа; переход `paper → live` — M6.
- **Telegram работает**: `chat_id` задан, `sendMessage` вернул `ok`, `notifications/status`
  показывает `telegram`. Владелец решил **оставить текущий токен** (2026-12-05); риск принят.
- **e2e Playwright пройден** (Firefox, `scripts/e2e_serve.py` + API). Frontend unit-тесты: 11.
- **CI:** remote `github.com/Akido22/QuantDesk`, первый прогон зелёный: ruff/format/mypy/pytest
  + import smoke (Windows) и typecheck/unit/build (Ubuntu).
- MOEX TLS в этой сети — только с `QUANTDESK_MOEX_VERIFY_TLS=false` (корпоративный корень
  не в OS-store, CA не найден). MT5-терминал есть (MetaQuotes-Demo), demo-смоук ждёт сессии.

## Дальше

- **M6 core «Live»** (ADR-010, отклонение от SPEC): **Bybit spot (testnet) + OANDA**, а не
  Binance; `ExecutionBroker`, машина состояний ордера, идемпотентность `orderLinkId`,
  реконсиляция, kill switch, трёхшаговое включение.
- **M6.1 «Брокеры РФ»** (ADR-009): T-Bank Invest API и ALOR OpenAPI на том же контракте,
  OAuth-refresh у ALOR, contract tests, реконсиляция RU-счетов, лимиты и алерты.
- Перед M6: вынести оптимизацию в huey, добавить шорты/лимитные ордера, включить `flatten`
  и per-strategy лимиты; e2e-сценарий paper.
- **Блокеры M6 по секретам (только в локальный `.env`):** Bybit **api key** (secret уже есть)
  и `QUANTDESK_BYBIT_TESTNET=true`; OANDA practice token + account id (аккаунта нет);
  ALOR client_id (refresh_token есть). T-Bank sandbox token получен, смоук пройден.
- После M6.1: зрелость M7 (MT5, MCP, метрики, бэкапы, e2e); IBKR снят (ADR-022).

## Открытые вопросы

- ~~Исполнение по акциям РФ~~ — **решено (ADR-009)**: T-Bank и ALOR зарегистрированы; оба
  адаптера в M6.1; токены владелец кладёт в `.env` (в чат не присылать)
- ~~Платный real-time US~~ — **решено (ADR-009)**: нет и не будет; US остаются на Yahoo delayed
- Bybit vs Binance — **решено (ADR-010)**: Bybit spot вместо Binance в ядре M6, testnet первым
- Охват Мосбиржи: только акции `TQBR` или ещё фьючерсы/облигации/индексы?
- Где взять корректный корневой сертификат для `iss.moex.com`, чтобы не отключать проверку TLS?
- ~~Telegram: перевыпустить токен~~ — **решено (2026-12-05): оставляем текущий**, `chat_id` задан.
