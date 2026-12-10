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

`ready=true`; blockers пустые. Warnings (`bridge`, reconciliation) прочитать.

## 2. Env

```env
QUANTDESK_LIVE_TRADING_ENABLED=true
QUANTDESK_LIVE_BROKER=mt5        # или bybit / tbank
QUANTDESK_LIVE_ALLOW_SHORTS=false
```

- Bybit: `BYBIT_TESTNET=true` для testnet; production — только осознанно.
- T-Bank: `TBANK_SANDBOX=true`.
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

## 6. Production checklist

- [ ] demo/testnet прогон ≥ 1 недели
- [ ] свежий backup
- [ ] лимиты проверены
- [ ] Telegram/алерты работают
- [ ] MT5 terminal / bridge живы
- [ ] известен ручной kill switch
- [ ] есть план отката и ответственный

## Ограничения

- Readiness не заменяет preflight/reconcile.
- Автobackup нет: запускать `scripts/backup.py create` вручную/по расписанию.
- Live-сессия живёт в процессе API; рестарт снимает arm/enable.
