# ADR-037: Demo-soak и T-Bank readiness без реальных денег

- **Дата:** 2026-12-11
- **Статус:** принято
- **Связанные:** ADR-036 (live readiness), ADR-012 (T-Bank adapter), ADR-010/011 (live gate)

## Контекст

ADR-036 дал единый read-only чеклист readiness, но перед production-решением
не хватало двух вещей:

1. повторяемого доказательства, что gate остаётся `ready=true`, а брокер живой
   на протяжении demo-прогона (несколько дней), а не в один момент времени;
2. явной проверки, что T-Bank работает на sandbox-эндпоинте и что токен видит
   хотя бы один аккаунт. `TbankBroker.health()` возвращал `True` даже при пустом
   списке аккаунтов, то есть мог пропустить нерабочий/просроченный доступ.

При этом включать реальные деньги и автоматизировать preflight/arm/enable
запрещено: всё, что добавляется, должно быть read-only.

## Варианты

**A. Ручной чеклист в runbook.** Дёшево. Минусы: нет воспроизводимого evidence,
легко «забыть» прогнать readiness повторно.

**B. Отдельный soak-сервис/воркер.** Плюсы: расписание. Минусы: новая фоновая
запись и состояние, лишняя сложность для этапа готовности.

**C. CLI-скрипт `scripts/live_soak.py` поверх существующего API + усиление
readiness/health.** Плюсы: использует уже проверенные read-only endpoints,
ничего не включает, отчёт JSON сохраняется как артефакт. Минусы: требует
запущенного API и admin-кредов в окружении.

## Решение

Выбран **C**:

- `scripts/live_soak.py` делает N циклов (по умолчанию 5, интервал 60 c),
  каждый цикл вызывает `GET /live/status` и `GET /live/readiness`; опционально
  `--reconcile` вызывает `POST /live/reconcile` (только чтение ордеров у
  брокера + локальное обновление статусов). Preflight/arm/enable, ордера и
  отмены не вызываются никогда.
- Exit code `1`, если readiness false, broker unhealthy или цикл упал; `0` —
  все циклы зелёные.
- Readiness получил warning `tbank_sandbox` для T-Bank: `false` означает
  production Invest API и требует отдельного ручного решения; warning не
  блокирует, но виден в soak-отчёте.
- `TbankBroker.health()` теперь read-only проверяет `GetAccounts` /
  `GetSandboxAccounts`: пустой список или несовпадение с
  `QUANTDESK_TBANK_ACCOUNT_ID` → `False`. Ордерные методы не вызываются.
- Runbook получил раздел demo-soak и расширенный production checklist
  (≥ 7 дней demo, backup, лимиты, alerts, T-Bank sandbox account, ручное
  одобрение).

## Последствия

Проще: готовность подтверждается JSON-отчётом и воспроизводимой командой;
T-Bank с нерабочим аккаунтом больше не считается здоровым.

Сложнее: soak требует работающего API и admin-кредов в env; health T-Bank
теперь делает один дополнительный read-only вызов (он и раньше был).

Если направление окажется неверным, soak можно заменить на CI-джобу без
изменения API; readiness-проверки останутся полезными независимо.

## Проверка

- `test_live_soak.py`: default-путь не вызывает reconcile; `--reconcile` вызывает
  его только при здоровом брокере; readiness false → exit 1; HTTP-источник
  дергает только login/status/readiness.
- `test_live_readiness.py`: T-Bank production → warning `tbank_sandbox`, не blocker;
  sandbox → warning отсутствует.
- `test_tbank_broker.py`: health false при пустом списке аккаунтов и при
  несовпадении account id; false при HTTP 5xx.
