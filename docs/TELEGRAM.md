# Telegram: уведомления и интерактивный бот

Документ описывает два независимых сценария:

1. **Уведомления о сигналах** — их отправляет API/worker через
   `app/services/notifications.py` (`Notifier` → `TelegramChannel`).
2. **Интерактивный бот** — отдельный процесс `scripts/telegram_bot.py` с
   long polling: `/status`, `/signals`, `/scan`, `/help`.

Бот не выставляет ордера, не вызывает live-торговлю и не меняет состояние
риск-движка. `/scan` только запускает обычный прогон скринера и сохраняет
сигналы в БД, как ручной запуск из API.

## Настройка

Все параметры читаются из `.env` (префикс `QUANTDESK_`) и окружения:

| Переменная | Назначение |
| --- | --- |
| `QUANTDESK_TELEGRAM_ENABLED` | Включает Telegram-канал уведомлений (`true`/`false`). |
| `QUANTDESK_TELEGRAM_BOT_TOKEN` | Токен бота от BotFather. Секрет, в git не попадает. |
| `QUANTDESK_TELEGRAM_CHAT_ID` | Разрешённые chat ID через запятую, точку с запятой или пробел. |

`QUANTDESK_TELEGRAM_CHAT_ID` используется и как получатель уведомлений, и как
список чатов, которым бот отвечает. Групповые chat ID отрицательные — это
допустимо, например:

```dotenv
QUANTDESK_TELEGRAM_BOT_TOKEN=123456:fake-token
QUANTDESK_TELEGRAM_CHAT_ID=123456789,-1001234567890
```

Для канала уведомлений `build_notifier` отправляет в первый chat ID из списка.
Не коммитьте `.env`, `logs/` и `data/` — это запрещено правилами проекта.

## Если Telegram недоступен

В некоторых сетях TCP до pi.telegram.org:443 блокируется (connect timeout),
хотя остальной интернет работает. Проверка:

`powershell
Test-NetConnection api.telegram.org -Port 443
`

Варианты без изменения кода:

`dotenv
# локальный HTTP/SOCKS-прокси или VPN-gateway
QUANTDESK_TELEGRAM_PROXY=http://127.0.0.1:1080
# либо собственный gateway, совместимый с Bot API
QUANTDESK_TELEGRAM_API_BASE=http://127.0.0.1:8081
`

Notifier теперь fail-fast: 3 с/попытка, 2 попытки, затем circuit breaker 60 с;
недоступность Telegram не блокирует скринер и API.

## Запуск бота

Из корня репозитория:

```powershell
.venv\Scripts\python.exe scripts\telegram_bot.py
```

Полезные флаги:

```powershell
# короткий long poll (быстрее реакция на Ctrl+C, больше запросов)
.venv\Scripts\python.exe scripts\telegram_bot.py --poll-timeout 5

# таймаут обычных запросов sendMessage/getUpdates
.venv\Scripts\python.exe scripts\telegram_bot.py --request-timeout 15
```

Остановка — `Ctrl+C` (SIGINT/SIGTERM). Бот завершает текущий long poll и
выходит; API и worker он не затрагивает. Логи пишутся в
`logs/telegram-bot.log` в JSON-формате.

Процесс завершится с кодом `2`, если не задан токен или список chat ID, и с
кодом `1`, если Telegram отверг токен (`401`/`404`).

## Команды

| Команда | Что делает |
| --- | --- |
| `/status` | Версия, env, общее состояние, БД, worker (heartbeat), схема БД, торговый режим и статус live-переключателя. Использует существующий `StatusService`. |
| `/signals` | Последние 5 сохранённых сигналов: id, side, symbol, timeframe, created_at, стратегия. Читает через `SignalRepository`. |
| `/scan` | Один прогон `ScreenerService` по H1. Возвращает счётчики: инструменты, стратегии, новые сигналы, пропуски по cooldown, ошибки, время. |
| `/help`, `/start` | Список команд и политика доступа. |

Команды можно писать как `/status@QuantDeskBot` — суффикс с именем бота
отбрасывается.

### `/scan`: cooldown, TTL и отсутствие уведомлений

* Используется тот же `ScreenerService`, поэтому cooldown
  (`QUANTDESK_SCREENER_COOLDOWN_HOURS`) и TTL
  (`QUANTDESK_SCREENER_SIGNAL_TTL_HOURS`) соблюдаются как при обычном прогоне.
* На время скана берётся блокировка `screener:auto` — та же, что у worker.
  Если автоскринер уже работает, бот ответит «Сканирование уже выполняется».
* Уведомления отключены: `disabled_notifier()` создаёт `Notifier` с
  `NullChannel` (`name="disabled"`). Это исключает рекурсию «команда → сигнал →
  новое Telegram-уведомление».
* Один chat не может запускать скан чаще раза в 30 секунд.

## Политика доступа

* Бот отвечает **только** chat ID из `QUANTDESK_TELEGRAM_CHAT_ID`.
  Сообщения из других чатов игнорируются (без ответа) и пишутся в лог
  с уровнем warning.
* Если токен или список chat ID не задан, бот **не запускается**. Это
  сознательно: без списка разрешённых чатов невозможно безопасно
  аутентифицировать команду.
* Разрешённый чат считается доверенным оператором: он может смотреть статус,
  сигналы и запускать `/scan`. Деструктивных команд (ордера, отмена, live) в
  боте нет.
* Токен, URL запросов и текст HTTP-исключений никогда не попадают в логи:
  в сообщениях только тип ошибки и HTTP-статус. `httpx`-ошибки содержат URL с
  токеном, поэтому логируется только `type(exc).__name__`.

## Задержки отправки уведомлений и circuit breaker

Раньше `TelegramChannel` использовал один таймаут 10 секунд без повторов:
один «зависший» сигнал мог задержать весь батч. Теперь:

* таймаут одной попытки — **3 с** (connect — до 1.5 с);
* не более **2 попыток** на одно сообщение; повторяются сетевые ошибки,
  таймауты, `429` и `5xx`; `4xx` (кроме `429`) не повторяются;
* процесс-local circuit breaker: после **3 подряд** неудачных отправок канал
  пропускает отправки на **60 с** и пишет в лог одно предупреждение
  `telegram circuit opened`. По истечении cooldown пропускается одна пробная
  отправка; успех закрывает breaker, ошибка снова его открывает.

Breaker живёт в экземпляре `TelegramChannel` (то есть в процессе API/worker).
Он не является межпроцессным состоянием и не сохраняется между перезапусками.
Поведение остальных каналов (`log`, `stub`) не изменилось.

## Troubleshooting

| Симптом | Причина и действие |
| --- | --- |
| `409 Conflict: terminated by other getUpdates request` | У бота уже есть long poller или включён webhook. Остановите второй экземпляр либо удалите webhook (`deleteWebhook`) в BotFather/API. Бот сам повторяет запрос с backoff 30 с и не падает. |
| Бот не отвечает | Проверьте, что ваш chat ID есть в `QUANTDESK_TELEGRAM_CHAT_ID`; чужие чаты игнорируются. |
| `401 Unauthorized` | Неверный/отозванный токен. Бот корректно завершится с кодом 1. |
| Сообщения не приходят, статус `stub` | `QUANTDESK_TELEGRAM_ENABLED=false` или не заданы токен/chat ID. Проверьте `/api/v1/notifications/status` под авторизацией. |
| Уведомления «молчат» после серии ошибок | Открыт circuit breaker (60 с). Это ожидаемо; в `logs/app.log` будет одна запись `telegram circuit opened`. |
| `/scan` долго выполняется | Прогон идёт по всей вселенной инструментов; это обычный `ScreenerService`. Бот последовательный, на время скана другие команды ждут. |

## Проверки

```powershell
.venv\Scripts\python.exe -m pytest backend/tests/unit/test_notifications.py backend/tests/unit/test_telegram_bot.py -q
.venv\Scripts\python.exe -m ruff check backend/app/services/notifications.py backend/app/services/telegram_bot.py scripts/telegram_bot.py
.venv\Scripts\python.exe -m mypy backend/app/services/notifications.py backend/app/services/telegram_bot.py scripts/telegram_bot.py
```
