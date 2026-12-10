# ADR-036: Live readiness checklist

- **Дата:** 2026-12-10
- **Статус:** принято
- **Связанные:** ADR-010/011 (live gate), ADR-034 (MT5)

## Контекст

Preflight проверял только broker/equity. Перед real-money нужен единый read-only
чеклист: backup, risk limits, окружение, сессия и понятные блокеры.

## Решения

1. `GET /api/v1/live/readiness` (любой авторизованный пользователь):
   - read-only, не создаёт nonce, не отправляет и не отменяет ордера;
   - checks: `master_switch`, `broker_configured`, `broker_healthy`,
     `account_funded`, `risk_limits`, `backup_recent`;
   - warnings: `demo_environment` (production/mainnet/bridge), `reconciliation`,
     `notification_channel`.
2. `ready = все blockers ok`; warnings не блокируют, но показываются.
3. Backup считается свежим, если последняя папка в `<data_dir>/../backups`
   моложе **48 часов**; иначе blocker.
4. UI Live показывает карточку readiness и список блокеров/предупреждений.
5. Preflight остаётся обязательным шагом и делает reconcile; readiness его не заменяет.

## Проверка

- Без backup: `backup_recent` в blockers, `ready=false`.
- После создания папки backup: `ready=true`.
- Без broker: `broker_configured` blocker.
- **487 backend passed**.

## Ограничения

- Автоматического backup по расписанию нет — только `scripts/backup.py create`.
- Для MT5 environment=`bridge`; demo/prod нужно подтверждать вручную.
- Readiness не проверяет audit-chain и news/macro-флаги.
