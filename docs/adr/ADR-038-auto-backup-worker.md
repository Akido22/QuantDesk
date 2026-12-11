# ADR-038: Автоматические бэкапы в worker

- **Дата:** 2026-12-11
- **Статус:** принято
- **Связанные:** ADR-013 (backup/restore), ADR-036 (live readiness)

## Контекст

`scripts/backup.py` умел создавать/проверять/восстанавливать backup, но запускался
только вручную. Live readiness требует backup моложе 48 часов.

## Решения

1. Worker регистрирует `periodic_backup`:
   - cron `minute=15`, `hour=*/N`; `N = QUANTDESK_BACKUP_INTERVAL_HOURS` (1..24, default 24);
   - `QUANTDESK_BACKUP_ENABLED=true` по умолчанию;
   - вызывает `scripts.backup.create_backup` напрямую (VACUUM INTO), без shell.
2. `backups/<yyyyMMdd-HHmmss>/` под `<data_dir>.parent`; root внутри `data/` отклоняется.
3. Неблокирующий lock `backup:auto`; занятый лок = skip, воркер не ждёт.
4. Retention `QUANTDESK_BACKUP_KEEP` (1..90, default 7): только после успешного
   backup; newest и только что созданный не удаляются.
5. Пропуски: disabled, no-data, no-database; ошибка логируется, воркер продолжает.

## Проверка

- 52 targeted tests; full suite 561.
- Path traversal (`stamp`) и backup-root-в-data отклоняются.
- Retention удаляет только старые завершённые backup (manifest.json).

## Ограничения

- Внешний Task Scheduler остаётся альтернативой/для ручного backup.
- Backup копирует Parquet целиком; на больших данных занимает время/место.
- Lock TTL = интервал; после аварийного падения возможен пропуск до истечения.
