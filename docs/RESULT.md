# RESULT — журнал выполнения плана

DSH дописывает сюда блоки по шагам. Формат — docs/PROTOCOL.md §2.

## Интеграция банка sb (шаги 1–8 от 24.12.2026)

## Шаг 1. config.py — URL СБ, учётные данные, CA-сертификат

**Статус:** выполнено

**Что изменилось:** `config.py` — `parse_opt_str_env`; `BANK_URLS["sb"]` =
ecomtest (TEST_MODE) / epay; `SB_REGISTER_PATH`, `SB_STATUS_PATH`,
`SB_USERNAME/SB_PASSWORD/SB_RETURN_URL/SB_MERCHANT_LOGIN/SB_PAYMENT_SERVICE_IDS/SB_CA_BUNDLE`;
`CALLBACK_URLS["sb_paid"]`; `BANK_CONFIG["sb"]["ca_bundle"]`.
Скопирован `certs/russian_trusted_root_ca.pem` из test_upk_sb.

**Проверка:** `python -c "import config; ..."` →
`https://ecomtest.sberbank.ru /ecomm/gw/partner/api/v1/register.do /var/www/html/sbp_mq_dev/certs/russian_trusted_root_ca.pem`

## Шаг 2. models/schemas.py — поле orderId в PayloadItem

**Статус:** выполнено

**Что изменилось:** `models/schemas.py` — `orderId: Optional[str] = None`.

**Проверка:** `PayloadItem(requestId='1', orderId='x').model_dump()` →
`{'requestId': '1', 'qrPayload': None, 'errorMessage': None, 'orderId': 'x'}`

## Шаг 3. bank_sb.py — флоу register.do

**Статус:** выполнено

**Что изменилось:** `modules/api_bank_client/bank_sb.py` — `_build_register_payload`
(маппинг по эталону test_upk_sb/main.py), `_parse_register_result` (errorCode=0 →
orderId + externalParams.sbpPayload), `send_request` переписан под register.do
(троттлинг 3+1с, 3 ретрая, FatalBankError сохранены; агрегат — PayloadItem+orderId),
`verify_ssl` из `ca_bundle`. LSP: 0 diagnostics.

**Проверка:** юнит-проверка маппинга и разбора ответа (orderNumber, merchantLogin,
sessionTimeoutSecs=qrTtl×60, jsonParams, errorCode≠0) — ok.

## Шаг 4. Эмуляция коллбэка СБ в worker

**Статус:** выполнено (живая проверка — шаг 7)

**Что изменилось:** `modules/worker/file_processor.py` — в ветке 202→sended при
`bank == "sb"`: результаты register.do → `PayloadItem[]` →
`handle_callback_for_bank("sb", items)` (SOAP ProcessPayload в 1С). Ошибка
эмуляции не переводит файл в error — `callback_error` в результате файла + лог.

**Проверка:** код-ревью; LSP: 0 diagnostics.

## Шаг 5. callback_base — ключ orderID в SOAP-payload

**Статус:** выполнено

**Что изменилось:** `modules/callback_base.py` — перед отправкой в SOAP
`orderId` переименовывается в `orderID` (только если непустой; ci/vtb не затронуты).

**Проверка:** код-ревью; LSP: 0 diagnostics.

## Шаг 6. Маршрут-заглушка callback_sb_paid

**Статус:** выполнено

**Что изменилось:** новый `routes/callback_sb_paid.py` (POST /callback_sb_paid —
лог пакета + `{"status":"accepted","count":N}`, TODO: ТЗ СБ); зарегистрирован
в `routes/__init__.py`.

**Проверка:** `/openapi.json` содержит `/callback_sb_paid`.

## Шаг 7. .env + живой smoke-тест на dev

**Статус:** выполнено частично — стенд готов, отправка тестового задания
ожидается Бориса

**Что изменилось:**
- `.env` (в .gitignore): добавлены `SB_USERNAME=P_6167208511`, `SB_PASSWORD`
  (со стенда test_upk_sb), `SB_RETURN_URL`, `SB_MERCHANT_LOGIN=IVC_47345283`,
  `SB_PAYMENT_SERVICE_IDS=`.
- Рестарт `sbp_mq-dev.service` + 3 воркеров — health ok (rabbitmq, redis, workers).
- Подготовлено тестовое задание: `/sbp/mq_dev/sb/zkh_azov/999001.json`
  (1 запрос, amount=170 = 1,70 руб, requestId=999001, retailer=IVC_47345283,
  лс 987000100001899) + `/sbp/mq_dev/jobs/sb@zkh_azov@998.json`; lock сброшен.
- `/create_payload_mq/sb/zkh_azov/998/status` → pending.

**Примечание:** старые pending-задания 1С `sb@zkh_azov@1658/1659` (от 22.12,
реальные суммы долгов 95,20–12541,06 руб) НЕ тронуты — намеренно оставлены.
Отправка: `curl http://localhost:8512/create_payload_mq/sb/zkh_azov/998`.

### Тест Бориса 24.12.2026 12:03 — Job sb@zkh_azov@1680 (35 запросов, 12353.json)

**Результат:** сквозной поток отработал — MQ → worker → банк → `sended/` →
эмуляция коллбэка → SQLite-fallback резолв base (35/35) → SOAP
`ProcessPayload` → 1С `zkh_azov ОК 35` → job в `success/` (17,86 сек).

**Ошибка банка:** все 35 запросов — `errorCode=5: Доступ запрещен` на
`ecomtest.sberbank.ru` (dev `TEST_MODE=true` ушёл в тестовый контур СБ,
а учётка `P_6167208511` боевая). Исправлено: `BANK_URLS["sb"]` — всегда
`https://epay.sberbank.ru` (как стенд; решение Бориса). Сервисы перезапущены.

**Пояснено (не баг):** `task:{task_id}` пишется только в конце Job, поэтому
при эмуляции коллбэка `task_info` пуст — base резолвится через
SQLite-fallback (записи сделаны тем же воркером до отправки в банк).
Записано в `docs/pitfalls.md` (2 записи).

**Статус:** готово к повторному прогону на epay.

### Тест Бориса 24.12.2026 12:17 — Job sb@zkh_azov@1681 (35 запросов, 12354.json, epay)

**Результат: полный успех.** Все 35 запросов `register.do` на
`epay.sberbank.ru` вернули `errorCode=0`: `orderId` (01a2a757-…)
+ `qrPayload` (`https://qr.nspk.ru/…`). Троттлинг 3+1с — 20,53 сек.
Далее: файл → `sended/`; эмуляция коллбэка: резолв base 35/35,
SOAP-payload с ключом `orderID` (переименование сработало);
`ProcessPayload` → 1С **`zkh_azov ОК 35`** (3,18 сек);
Redis=35, SQLite=35 удалены; job → `success/` (26,31 сек).

Сквозной цикл 1С-задание → register.do → SOAP в 1С подтверждён на боевом
хосте epay. QR зарегистрированы с TTL 90 дней (qrTtl=129600 мин).
### 24.12.2026 ~13:49 — резолв base через Redis для СБ-эмуляции (вопрос Бориса)

**Диагноз (живой тест):** `req:{rid}→task_id` в Redis работает, но
`task:{task_id}` пишется только в конце Job → `task_info: 0` →
постоянный SQLite-fallback.

**Фикс:** `modules/callback_base.py` — шаг 2 `resolve_bases_for_requests`:
при пустом `get_result` читать `get_progress(tid)` (progress:* пишется
в начале Job, содержит bank/base/job_id). LSP: 0 diagnostics.

**Проверка:** тест `TESTDEBUG` — до фикса `base: None`, после:
`Найдено base: 1/1, task_info: 1` (Redis, без fallback). Воркеры
перезапущены. Запись в `docs/pitfalls.md` (старую запись не редактировал —
добавил новую по правилу).
