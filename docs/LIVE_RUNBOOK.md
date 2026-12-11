# Live runbook

> Live-торговля по умолчанию выключена. Включать только осознанно, на demo/testnet,
> и только после прохождения readiness. Не является инвестиционной рекомендацией.

## 1. Preconditions

```powershell
# API и UI запущены
curl http://127.0.0.1:8000/healthz

# Свежий backup (readiness требует < 48 часов)
.\.venv\Scripts\python.exe scripts\backup.py create
```

Проверить:

```http
GET /api/v1/live/readiness
```

`ready=true`; blockers пустые. Warnings (`bridge`, `tbank_sandbox`, reconciliation) прочитать.

## 2. Env

```env
QUANTDESK_LIVE_TRADING_ENABLED=true
QUANTDESK_LIVE_BROKER=mt5        # или bybit / tbank
QUANTDESK_LIVE_ALLOW_SHORTS=false
```

- Bybit: `QUANTDESK_BYBIT_TESTNET=true` для testnet; production — только осознанно.
- T-Bank: `QUANTDESK_TBANK_SANDBOX=true` (sandbox endpoint).
- MT5: demo-счёт; environment в readiness = `bridge`, подтвердить вручную.

## 3. Enable (три шага, admin)

1. `POST /api/v1/live/preflight` — broker, equity, reconcile.
2. `POST /api/v1/live/arm` с nonce — короткий токен.
3. `POST /api/v1/live/enable` с токеном и фразой `ENABLE LIVE`.

В UI: Live → Preflight → Arm → Enable.

## 4. Orders / kill switch

- Ордер проходит `RiskEngine`; лимиты: `max_order_notional`, `max_position_notional`,
  `max_open_positions`, `max_daily_loss`, `max_gross_exposure`, `max_leverage`,
  `max_risk_per_trade_pct`.
- `POST /api/v1/live/kill-switch?flatten=true` — отменить ордера и закрыть позиции.
- `POST /api/v1/live/disable` — немедленно выключить сессию.

## 5. Incident

1. Kill switch (flatten при необходимости).
2. Disable live.
3. Сверить позиции в брокере.
4. Сделать backup и сохранить audit log.
5. Разбор: не включать до устранения причины.

## 6. Demo-soak (read-only, без реальных денег)

`scripts/live_soak.py` гоняет N циклов против запущенного API и пишет JSON-отчёт.
По умолчанию он **только читает**: `GET /live/status` и `GET /live/readiness`
каждый цикл; никаких preflight/arm/enable, ордеров и отмен.

```powershell
$env:QUANTDESK_ADMIN_EMAIL = "admin@quantdesk.local"
$env:QUANTDESK_ADMIN_PASSWORD = "..."   # только из окружения, не из argv

# 5 циклов с интервалом 60 c
.\.venv\Scripts\python.exe -m scripts.live_soak --cycles 5 --interval 60

# длинный demo-прогон с сохранением отчёта
.\.venv\Scripts\python.exe -m scripts.live_soak --cycles 120 --interval 3600 `
    --output logs\live-soak.json

# опционально: + POST /live/reconcile (читает ордера у брокера, локально
# обновляет статусы; ордера не ставит и не отменяет)
.\.venv\Scripts\python.exe -m scripts.live_soak --cycles 5 --interval 60 --reconcile
```

- `--base-url` по умолчанию `http://127.0.0.1:8000` (или `QUANTDESK_API_URL`).
- JSON: `environment`, `broker`, `broker_healthy`, `equity`, `readiness.blockers`
  / `warnings`, `cycles[]`, `errors[]`; с `--reconcile` — результат в `cycles[].reconcile`.
- Exit code `0` — все циклы `ready=true` и broker healthy; `1` — readiness false,
  broker unhealthy или ошибка цикла; `2` — нет кредов/неверные аргументы.
- `--reconcile` не требует arm/enable: reconcile только читает брокера и не
  является торговым действием. Если брокер не сконфигурирован/нездоров — шаг
  пропускается (`reconcile_skipped`).

## 7. Production checklist (manual approval, no real-money automation)

Ни readiness, ни soak не включают live и не заменяют ручное решение. Перед
включением (даже на demo/testnet) собрать evidence:

- [ ] demo/testnet soak **≥ 7 дней** подряд; `scripts/live_soak.py` зелёный,
      JSON-отчёты сохранены (`logs/live-soak.json`), разобраны warnings.
- [ ] свежий backup < 48 ч (`scripts/backup.py create`) и проверенный restore.
- [ ] risk limits заданы и проверены: `max_order_notional`, `max_position_notional`,
      `max_open_positions`, `max_daily_loss`, `max_gross_exposure`, `max_leverage`,
      `max_risk_per_trade_pct`.
- [ ] alerts/Telegram работают: тестовое уведомление получено.
- [ ] T-Bank: sandbox-аккаунт доступен (`broker_healthy=true`, equity > 0),
      `QUANTDESK_TBANK_SANDBOX=true`; readiness не показывает `tbank_sandbox`
      в warnings. Production Invest API — только после отдельного решения.
- [ ] MT5 terminal / bridge живы (если выбран MT5).
- [ ] ручной kill switch известен и проверен на demo; disable проверен.
- [ ] назначены ответственный за включение и окно отката; инцидент-план
      (раздел 5) согласован.

**Явное ручное одобрение:** включение выполняет admin тремя шагами
(preflight → arm → enable, раздел 3) после подписанного чеклиста. Автоматического
включения реальных денег нет; `live_soak.py` никогда не вызывает эти шаги.

## Ограничения

- Readiness не заменяет preflight/reconcile.
- Автобэкап отсутствует: запускать `scripts/backup.py create` вручную/по расписанию.
- Live-сессия живёт в процессе API; рестарт снимает arm/enable.
- Soak видит состояние процесса API; после рестарта его нужно запускать заново.
