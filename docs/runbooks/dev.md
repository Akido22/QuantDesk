# Runbook: локальный запуск и типовые проблемы

## Запуск

```powershell
.\run_dev.ps1          # первый запуск сам создаст .venv, поставит зависимости и .env
```

Поднимаются четыре процесса (логи — в `logs/`):

| Процесс | Адрес | Структурный лог | stdout / stderr |
|---|---|---|---|
| API (uvicorn + FastAPI) | http://127.0.0.1:8000 | `logs/app.log` (JSON) | `logs/api.log`, `logs/api.err.log` |
| Worker (huey consumer) | — | `logs/worker.log` (JSON) | `logs/worker.log`, `logs/worker.err.log` |
| MT5-мост | http://127.0.0.1:6600/healthz | — | `logs/mt5_bridge.log`, `logs/mt5_bridge.err.log` |
| Frontend (Vite) | http://127.0.0.1:5173 | — | `logs/vite.log`, `logs/vite.err.log` |

Полезные URL: `/healthz`, `/readyz`, `/docs`, `/openapi.json`, WS `/ws/status`.
Остановка — `Ctrl+C` в окне `run_dev.ps1`; скрипт гасит все процессы через `taskkill /T`.
MT5-мост можно не поднимать: `-NoBridge` (тогда провайдер `mt5` сразу недоступен).

Скрипт совместим с Windows PowerShell 5.1 и с pwsh 7 и намеренно написан латиницей:
PowerShell 5.1 читает `.ps1` без BOM как ANSI, и кириллица ломала бы разбор файла.

## Данные: загрузка, демо, бенчмарк

```powershell
# загрузить 30 дней 1h для всех инструментов (или кнопкой «Загрузить» на странице /data):
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType "application/json" `
  -Body '{"email":"admin@quantdesk.local","password":"admin-dev-password"}').access_token
1..4 | ForEach-Object {
  Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/instruments/$_/sync" `
    -Headers @{ Authorization = "Bearer $token" } `
    -ContentType "application/json" -Body '{"timeframe":"1h","days":30}'
}

# демо-данные без интернета и без ключей (не перезаписывает реальные):
python -m scripts.seed_demo_data --days 180

# бюджет SPEC §13 M1: 200 инструментов × 500 баров < 300 мс
python -m scripts.bench_duckdb --instruments 200 --bars 500
```

Загруженная история лежит в `data/bronze` и `data/silver` и переживает рестарт: повторная загрузка
не создаёт дублей (bronze дедуплицируется при чтении, silver пересобирается).

## Сигналы: юниверс, скринер, подтверждение

```powershell
# 1. зарегистрировать юниверс (идемпотентно; --dry-run показывает, что будет добавлено)
python -m scripts.discover_universe --moex 60 --binance 35 --us 24 --fx 10

# 2. догрузить 1h-историю (пропускает инструменты, у которых уже есть данные)
python -m scripts.ingest_universe --days 60 --pause 0.15
#    перезагрузить всё принудительно: --force; только выбранные: --symbols MOEX:SBER YF:AAPL

# 3. прогнать скринер (в UI — кнопка «Запустить скринер» на /signals)
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType "application/json" `
  -Body '{"email":"admin@quantdesk.local","password":"admin-dev-password"}').access_token
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/screener/run `
  -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" `
  -Body '{"timeframe":"1h"}'

# 4. журнал сигналов и подтверждение
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/signals?status=new" -Headers @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/signals/1/acknowledge" `
  -Headers @{ Authorization = "Bearer $token" }
```

Повторный прогон в пределах `QUANTDESK_SCREENER_COOLDOWN_HOURS` (по умолчанию 12 ч) не создаёт
дубликат: сигнал попадает в `signals_skipped`, а не в журнал.

### Telegram

По умолчанию канал — заглушка: сообщение логируется, `GET /api/v1/notifications/status` отдаёт
`channel: "stub"`, скринер — `notifications_sent: 0`. Чтобы включить настоящую отправку:

```ini
QUANTDESK_TELEGRAM_ENABLED=true
QUANTDESK_TELEGRAM_BOT_TOKEN=123456789:ваш-токен-от-BotFather
QUANTDESK_TELEGRAM_CHAT_ID=ваш-chat-id
```

Перезапустите API; `notifications/status` должен показать `channel: "telegram"`. Токен в git не
попадает (`.env` в `.gitignore`).

## Бэктест

```powershell
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType "application/json" `
  -Body '{"email":"admin@quantdesk.local","password":"admin-dev-password"}').access_token

# запуск: стратегия, инструмент, период, издержки
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/backtests `
  -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" `
  -Body '{"strategy_key":"ema_cross","instrument_ids":[4],"timeframe":"1h",
          "start":"2026-10-01","end":"2026-12-01","initial_cash":10000,
          "commission_bps":5,"spread_bps":2,"slippage_bps":1}'

# история, отчёт, сравнение двух прогонов, CSV
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/backtests?limit=10" -Headers @{ Authorization = "Bearer $token" }
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/backtests/1" -Headers @{ Authorization = "Bearer $token" }
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/backtests/compare?ids=1,2" -Headers @{ Authorization = "Bearer $token" }
Invoke-WebRequest "http://127.0.0.1:8000/api/v1/backtests/1/export.csv" -Headers @{ Authorization = "Bearer $token" } -OutFile trades.csv

# проверка воспроизводимости: тот же запрос → тот же result_hash
```

Отчёт лежит в `data/reports/backtest-<id>.json` (git-ignored вместе с `data/`). Одинаковый запрос
на тех же данных обязан вернуть одинаковый `result_hash`; если хеши разошлись — это дефект
детерминизма, а не «шум».

## Оптимизация (walk-forward)

```powershell
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType "application/json" `
  -Body '{"email":"admin@quantdesk.local","password":"admin-dev-password"}').access_token

# запуск: 1h, окна 30/10/10 дней, random 100 испытаний, 4 процесса
$job = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/optimizations `
  -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" `
  -Body '{"strategy_key":"ema_cross","instrument_ids":[4],"timeframe":"1h",
          "start":"2026-10-01","end":"2026-12-01","sampler":"random","trials":100,
          "train_days":30,"test_days":10,"step_days":10,"workers":4,
          "objective":"sharpe"}'
$jobId = $job.job_id

# прогресс, отмена, отчёт, CSV
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/optimizations/$jobId" -Headers @{ Authorization = "Bearer $token" }
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/optimizations/$jobId/cancel" -Headers @{ Authorization = "Bearer $token" }
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/optimizations/$jobId/report" -Headers @{ Authorization = "Bearer $token" }
Invoke-WebRequest "http://127.0.0.1:8000/api/v1/optimizations/$jobId/export.csv" -Headers @{ Authorization = "Bearer $token" } -OutFile trials.csv
```

- `grid` — полный перебор; лимит 5000 комбинаций, `trials` игнорируется.
- `random` — seeded, детерминирован; невалидные комбинации отбрасываются до бэктеста.
- `optuna` — TPE, отдельное исследование на каждое окно; батчами по числу воркеров.
- Отмена проверяется между чанками размера `workers`; уже запущенные попытки доделываются,
  частичные результаты сохраняются.
- Задание живёт в потоке API: рестарт API его теряет (M5 перенесёт запуск в huey).
- Отчёт: `data/reports/optimization-<id>.json`; в БД — `optimization_jobs` и `optimization_trials`.

## Paper-счёт и риск-лимиты

```powershell
$token = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/auth/login `
  -ContentType "application/json" `
  -Body '{"email":"admin@quantdesk.local","password":"admin-dev-password"}').access_token
$h = @{ Authorization = "Bearer $token" }

# счёт и позиции
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/paper/account" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/paper/positions" -Headers $h

# ордер (сначала риск-движок)
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/paper/orders `
  -Headers $h -ContentType "application/json" `
  -Body '{"instrument_id":2,"side":"buy","qty":10,"timeframe":"1h"}'

# лимиты: только admin, изменения в audit log
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/risk/limits" -Headers $h
Invoke-RestMethod -Method Put -Uri http://127.0.0.1:8000/api/v1/risk/limits `
  -Headers $h -ContentType "application/json" `
  -Body '{"limits":[{"name":"max_order_notional","value":5000,"action":"reduce_size"}]}'
```

- Ордер проходит проверки **до** записи: дневной убыток, max открытых позиций, notional ордера и
  позиции, gross exposure, leverage, риск на сделку по стопу.
- Блокировка возвращает HTTP 409 и создаёт `rejected`-ордер с причиной; он виден в истории.
- `reduce_size` уменьшает количество, а не отклоняет ордер.
- Paper long-only: продажа закрывает длинную позицию, шорт отклоняется.
- Комиссия 5 б.п. (`QUANTDESK_PAPER_COMMISSION_BPS`); исполнение — по последнему закрытому бару.
- Всё пишется в `audit_log`: филлы, отказы, правки лимитов.

## Тесты и проверки

```powershell
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy

cd frontend
npm run typecheck
npm run build
cd ..

# сквозная проверка при запущенном стеке (health, auth, WS, инструменты, бары и индикаторы):
$env:QUANTDESK_ADMIN_EMAIL = "admin@quantdesk.local"
$env:QUANTDESK_ADMIN_PASSWORD = "admin-dev-password"
python -m scripts.smoke --base-url http://127.0.0.1:5173
```

## Типовые проблемы

**`/readyz` отдаёт `degraded`, компонент `worker` — `no heartbeat yet`.**
Worker не стартовал или упал. Смотрите `logs/worker.err.log`. Heartbeat пишется в таблицу
`locks` (`worker:heartbeat`) каждые 10 секунд; TTL — `QUANTDESK_WORKER_HEARTBEAT_TTL_SECONDS`.

**`/readyz` отдаёт 503, компонент `database` — `down`.**
Файл `data/quantdesk.db` занят, повреждён или каталог недоступен. Закройте лишние процессы,
проверьте `logs/app.log`.

**Логин не проходит.**
Администратор синхронизируется из `.env` при каждом старте API. После правки `.env` перезапустите API.

**`POST /sync` отвечает 400 «not available».**
Провайдер не умеет этот таймфрейм, а собрать его из младшего не из чего: сначала загрузите базовый
(`1h` для `4h`, `1m` для `5m/15m/30m`). Список доступных ТФ — в ответе `/api/v1/instruments`.

**`POST /sync` отвечает 502.**
Все источники цепочки упали. В `logs/app.log` будет `provider failed during ingest`; причина —
в `data/quantdesk.db`, таблица `ingest_runs` (колонки `provider`, `status`). Частые причины:
нет интернета, rate limit Yahoo (429), MOEX TLS.

**MOEX: `CERTIFICATE_VERIFY_FAILED: self-signed certificate in certificate chain`.**
Сеть (TLS-инспекция) не даёт проверить цепочку `iss.moex.com`. Диагностический обход —
`QUANTDESK_MOEX_VERIFY_TLS=false` в `.env` + перезапуск API (в логе будет WARNING). Флаг влияет
только на MOEX; в CI и продакшене должен оставаться `true` (ADR-003).

**EURUSD помечен `fallback`, данные от `yahoo`.**
Так и задумано: MT5 основной, но без запущенного терминала мост отдаёт
`terminal_available=false`, и цепочка уходит на Yahoo (`EURUSD=X`, Р15). Бейдж `fallback` —
честный провенанс, а не ошибка.

**График пустой.**
История ещё не загружена: `depth.bars = 0`. Нажмите «Загрузить» на `/data` или выполните `sync`.

**Скринер вернул `signals_created: 0`.**
Три частые причины: (1) окно кулдауна — смотрите `signals_skipped`; (2) у инструментов нет баров
(`instruments_scanned` меньше размера юниверса) — выполните `ingest_universe`; (3) нет ни одного
пересечения/пробоя на последнем баре — выберите другую стратегию или таймфрейм.

**`POST /screener/run` отвечает 400 «unknown strategy keys».**
Ключи стратегий — `ema_cross`, `rsi_reversion`, `bollinger_breakout`, `donchian_breakout`,
`macd_trend`; список с параметрами — `GET /api/v1/strategies`.

**`channel: "stub"` и `notifications_sent: 0`.**
Telegram не настроен (или `QUANTDESK_TELEGRAM_ENABLED=false`). Это ожидаемое поведение M2:
сообщения только логируются в `logs/app.log`. См. раздел «Telegram» выше.

**Оптимизация отвечает 400 «period is shorter than one train+test window».**
Период короче `train_days + test_days`; увеличьте период или уменьшите окна.

**Все окна пропущены: «not enough bars in IS/OOS».**
Для 1d-данных окно OOS должно вмещать `required_bars` выбранной стратегии (для EMA20/50 — 66
баров). Увеличьте `test_days` (например, 90) или возьмите 1h.

**После рестарта API задание оптимизации пропало.**
Так устроен M4: job выполняется в daemon-потоке API, история в БД сохраняется, но незавершённое
задание придётся запустить снова. Очередь huey — M5.

**Кнопка «Отменить» не меняет статус сразу.**
Отмена проверяется между чанками; текущий чанк (до `workers` попыток) доделывается. Дождитесь
статуса `cancelled`, частичные попытки уже в БД.

**Paper-ордер отвечает 400 «no 1h bars».**
У инструмента нет баров на выбранном ТФ: загрузите историю (`/data` → «Загрузить»).

**Paper-ордер отвечает 409.**
Сработал риск-лимит. Причина и `order_id` в теле ответа; ордер сохранён как `rejected`.
Проверьте `GET /api/v1/risk/limits` и историю `/paper`.

**PUT /risk/limits отвечает 403/400.**
Лимиты правит только admin; имя лимита должно совпадать с таблицей, действие — `reject` или
`reduce_size`.

**Юниверс пустой / `discover_universe` вернул 0.**
Проверьте сеть: MOEX может требовать `QUANTDESK_MOEX_VERIFY_TLS=false`, Yahoo и Binance — доступности.
Скрипт печатает counts по классам активов до записи; `--dry-run` ничего не пишет.

**Бэктест отвечает 400 «no closed bars».**
В выбранном периоде нет закрытых баров: проверьте `start`/`end`, таймфрейм и `depth.bars` инструмента.
Сначала загрузите историю (`/data` → «Загрузить» или `ingest_universe`).

**Бэктест на M1 идёт слишком долго.**
Известное ограничение M3: event-driven проход ~1.2 мс на бар, год M1 — порядка 10 минут (ADR-005).
Практично запускать на 1h/1d; оптимизация скорости — M4.

**Два одинаковых бэктеста дали разные `result_hash`.**
Это дефект детерминизма, а не ожидаемое поведение: одинаковые данные + конфиг обязаны давать
одинаковый хеш. Зафиксируйте оба `run_id` и откройте `data/reports/backtest-<id>.json`.

**`/healthz` моста показывает `terminal_available: false`.**
Пакет `MetaTrader5` не установлен или терминал не залогинен. Для данных это не критично
(форекс идёт из Yahoo), для live-исполнения MT5 понадобится на M6/M7.

**Порт занят.**
`run_dev.ps1 -ApiPort 8010 -WebPort 5174 -BridgePort 6601`.

**В `logs/vite.log` пусто, хотя Vite работает.**
Node буферизует stdout при перенаправлении в файл; несколько строк появляются не сразу.

**PowerShell не даёт запустить `.ps1` («blocked by software restriction policies»).**
Это политика машины (AppLocker/SRP), а не проблема скрипта. Запустите
`powershell -ExecutionPolicy Bypass -File .\run_dev.ps1`; если политика блокирует путь
целиком — перенесите проект в разрешённый каталог.

## Бэкап и восстановление

```powershell
.\scripts\backup.ps1
```

Пишет `backups/<yyyyMMdd-HHmmss>/quantdesk.db` (снимок `VACUUM INTO`, безопасен на живой базе)
и копии `data/bronze`, `data/silver`. Восстановление: остановить стек, заменить
`data/quantdesk.db` и каталоги Parquet, запустить снова.

Воркер делает такие бэкапы и сам: при `QUANTDESK_BACKUP_ENABLED=true` (по умолчанию) раз в
`QUANTDESK_BACKUP_INTERVAL_HOURS` часов (1..24, по умолчанию 24) он вызывает тот же
`create_backup` в `backups/<yyyyMMdd-HHmmss>/`, удерживая в таблице `locks` блокировку
`backup:auto` (взятие не блокирующее: занятый лок — пропуск тика). Хранятся последние
`QUANTDESK_BACKUP_KEEP` каталогов (1..90, по умолчанию 7); старые удаляются только после
успешного нового бэкапа, самый свежий не удаляется никогда. Если каталог `data/` или БД
отсутствуют либо пусты, цикл пропускается. Каталог `backups/` обязан лежать вне `data/`,
иначе бэкап отклоняется.

## Что делать перед коммитом

1. `pytest`, `ruff check`, `ruff format --check`, `mypy` — зелёные.
2. `cd frontend; npm run typecheck; npm run build` — без ошибок.
3. `python -m scripts.smoke` — стек отвечает.
4. `git status` не содержит `.env`, `data/`, `logs/`, `backups/`.
5. Обновлён `PROGRESS.md`.
