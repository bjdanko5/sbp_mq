# PLAN — что делать

DS пишет сюда шаги по формату из docs/PROTOCOL.md §2.

---

## Интеграция банка sb (Сбербанк, СБП/УПК) — по результатам успешного теста в test_upk_sb

**Основание:** хэндофф от 24.12.2026 (дневник pi, wing test_upk_sb): стенд
`/var/www/html/test_upk_sb` проверил боевой флоу СБ ПШ — `register.do`
(`errorCode=0`, `orderId`, `externalParams.sbpPayload`, `merchantLogin=IVC_47345283`),
эмуляция `callback_sb` → SOAP `ProcessPayload` в 1С (база `zkh_azov`) —
«zkh_azov ОК 1». Эталонные реализации: `test_upk_sb/sber_qr/client.py`,
`test_upk_sb/main.py` (маппинг + `--send-callback`), `test_upk_sb/docs/sberbank_flow.md`.

**Общие правила для всех шагов:**
- Стиль: только `logger` / `log_error_with_context`, `print` запрещён;
  UTF-8; самодокументирующийся код.
- Не ломать ci/vtb: все изменения обратной совместимы
  (поле `orderId` опционально, резолв base общий).
- `requestId` для 1С обязан быть числовым строкой (1С делает `Число(requestId)`).
- Сумма: `amount` из данных запроса (полная сумма на оплату долга —
  правило Бориса 24.12.2026); маппинг просто прокидывает `amount` как есть.
- Поле `jobId` в payload для 1С НЕ добавлять (сигнал раннего возврата).

## Шаг 1. config.py — URL СБ, учётные данные, CA-сертификат

**Что делать:**
1. Добавить утилиту `parse_opt_str_env(var_name)` (необязательная строка,
   по умолчанию `''`) — рядом с остальными `parse_*_env`. SB-переменные
   необязательны: ci/vtb-задачи не должны падать без них.
2. `BANK_URLS["sb"]`: `TEST_MODE=true` → `https://ecomtest.sberbank.ru`,
   иначе `https://epay.sberbank.ru` (заглушку `"https://sb.api.sberbank.ru/..."`
   заменить). Пути: `SB_REGISTER_PATH = "/ecomm/gw/partner/api/v1/register.do"`,
   `SB_STATUS_PATH = "/ecomm/gw/partner/api/v1/getOrderStatusExtended.do"`.
3. Переменные (через `parse_opt_str_env`, кроме перечисленных дефолтов):
   - `SB_USERNAME`, `SB_PASSWORD` — учётка родительского мерчанта ПШ
     (на стенде `P_6167208511`);
   - `SB_RETURN_URL` (дефолт `https://testmerchant.ru/return`) — fallback,
     если в запросе нет `redirectUrl`;
   - `SB_MERCHANT_LOGIN` — fallback-логин дочернего мерчанта (на стенде
     `IVC_47345283`), если в запросе нет `retailer`;
   - `SB_PAYMENT_SERVICE_IDS` — список через запятую (→ `nspk.paymentServiceIdList`);
   - `SB_CA_BUNDLE` — путь к CA-бандлу; дефолт: `BASE_DIR/certs/russian_trusted_root_ca.pem`
     (сертификат ecomtest подписан РУЦ Минцифры, в системном бандле certifi его нет);
     пустая строка → системный дефолт (`True`).
4. `BANK_CONFIG["sb"]`: добавить ключ `"ca_bundle"` со значением из п.3.
5. Скопировать `certs/russian_trusted_root_ca.pem` из
   `/var/www/html/test_upk_sb/certs/` в `certs/` проекта (публичный корневой
   сертификат, не секрет).

**Файл(ы):** `config.py`, `certs/russian_trusted_root_ca.pem` (новый).

**Ожидаемый результат:** `config.BANK_URLS["sb"]` — реальный URL СБ;
все `SB_*` читаются из .env без падения при отсутствии.

**Как проверить:**
`cd /var/www/html/sbp_mq_dev && python -c "import config; print(config.BANK_URLS['sb'], config.SB_REGISTER_PATH, config.SB_CA_BUNDLE)"`
(ожидаемо: ecomtest-URL при TEST_MODE=true в .env, путь register.do, путь сертификата).

## Шаг 2. models/schemas.py — поле orderId в PayloadItem

**Что делать:** добавить в `PayloadItem` поле `orderId: Optional[str] = None`.
Сейчас `extra='ignore'` — `orderId` теряется при валидации и `model_dump()`
(хэндофф п. (a)); без поля `orderId` из ответа СБ не доживёт до SOAP в 1С.

**Файл(ы):** `models/schemas.py`.

**Ожидаемый результат:** `PayloadItem(requestId="1", orderId="x").model_dump()`
содержит ключ `orderId`.

**Как проверить:**
`python -c "from models.schemas import PayloadItem; print(PayloadItem(requestId='1', orderId='x').model_dump())"`

## Шаг 3. modules/api_bank_client/bank_sb.py — флоу register.do

**Что делать:** переписать `BankSB.send_request` (сохранив сигнатуру и
возвращаемый кортеж `(response, error)`):

1. Маппинг элемента запроса (`QRCodeRequestItem` из файла) в тело
   `register.do` — по эталону `test_upk_sb/main.py` + `sber_qr/client.py`:
   - `requestId` → `orderNumber` (номер заказа в системе Партнёра);
   - `amount` → `amount` (копейки, прокидкой);
   - `qrTtl` (мин) → `sessionTimeoutSecs` = `qrTtl * 60` (если поле есть);
   - `redirectUrl` → `returnUrl` (fallback — `config.SB_RETURN_URL`);
   - `paymentPurpose` → `description`;
   - `retailer` → `merchantLogin` (логин дочернего мерчанта, fallback —
     `config.SB_MERCHANT_LOGIN`);
   - остальные ключи (`persAcctIvc`, `persAcctGis`, `period`, `payerAddress`,
     `serviceCode`, …) → `jsonParams` (значения строками);
   - в `jsonParams` добавить `"qrType": "DYNAMIC_QR_SBP"`,
     `"sbp.scenario": "C2B"` (+ `nspk.paymentServiceIdList` при
     `config.SB_PAYMENT_SERVICE_IDS`);
   - общие поля: `userName`/`password` — `config.SB_USERNAME`/`SB_PASSWORD`,
     `currency: "643"`.
   Вынести маппинг в отдельный метод (например `_build_register_payload(item)`).
2. POST по одному в `config.BANK_URLS["sb"] + config.SB_REGISTER_PATH`.
   Троттлинг и ретраи СОХРАНИТЬ как есть: пачки по 3 + пауза 1 с,
   3 попытки на запрос, `FatalBankError` после исчерпания попыток.
3. Обработка ответа `register.do`:
   - HTTP 5xx / сетевые ошибки → ретрай (как сейчас);
   - HTTP 4xx → без ретрая, в агрегат запись ошибки;
   - `errorCode == "0"` (сравнение через `str(...)`) → успех:
     `orderId` из ответа, `qrPayload` = `externalParams.sbpPayload`;
   - `errorCode != "0"` → без ретрая, элемент с `errorMessage`
     вида `"errorCode=<код>: <errorMessage>"` (формат как в
     `test_upk_sb/main.py`); если нет `sbpPayload` при успешном коде —
     тоже `errorMessage` (как на стенде).
4. Агрегат (fake-202 ответ, `json=` список) — элементы в формате
   `PayloadItem` + `orderId`:
   `{"requestId": ..., "qrPayload": ..., "errorMessage": ..., "orderId": ...}`
   (успех: `errorMessage=None`, `orderId` заполнен; ошибка: `qrPayload=None`).
5. `__init__`: `self.verify_ssl = config.BANK_CONFIG["sb"]["ca_bundle"] or True`
   (httpx `verify` принимает путь к файлу).
6. `send_request_patch`, `parse_response`, `get_callback_url` — не менять
   (блокировка QR для СБ — ждём ТЗ банка).

**Файл(ы):** `modules/api_bank_client/bank_sb.py`.

**Ожидаемый результат:** клиент отправляет по одному в `register.do`
с корректным маппингом, возвращает агрегат-202 со списком результатов
в формате `PayloadItem` (+`orderId`).

**Как проверить:**
`python -c "import config; from modules.api_bank_client.bank_sb import BankSB; c=BankSB(); import asyncio; item={'requestId':'1197231','retailer':'IVC_47345283','amount':250,'qrTtl':129600,'persAcctIvc':'987000100001899','period':'122026','paymentPurpose':'x','serviceCode':'522114596','redirectUrl':'https://example.com/r'}; p=c._build_register_payload(item); assert p['orderNumber']=='1197231' and p['merchantLogin']=='IVC_47345283' and p['sessionTimeoutSecs']==129600*60 and p['jsonParams']['qrType']=='DYNAMIC_QR_SBP'; print('ok')"`

## Шаг 4. Эмуляция коллбэка СБ в worker — после успешной отправки файла

**Что делать:** в `modules/worker/file_processor.py`, в ветке
`response.status_code == 202` после перемещения файла в `sended/`:
если `bank == "sb"` — собрать из `response.json()` список
`models.schemas.PayloadItem` и вызвать
`modules.callback_base.handle_callback_for_bank("sb", items)`
(эмуляция пакетного коллбэка Центринвеста — `test_upk_sb/docs/sberbank_flow.md`,
шаг 4: пакет `requestId ↔ orderId ↔ qrPayload` уходит в SOAP `ProcessPayload` 1С).
Оборачивает в `try/except`: ошибка эмуляции НЕ переводит файл в error
(файл уже в `sended/`) — логировать через `log_error_with_context` и
добавить в результат файла поле `callback_error` (текст).
Импорт `handle_callback_for_bank` — локальный (внутри ветки), как сделано
в `job_processor.py` с `mq_client`.

**Примечание:** резолв base для СБ-задач (хэндофф п. (b)) уже работает:
`req:{requestId} → task_id` сохраняется в Redis ДО вызова банка
(file_processor, шаг 5), `callback_base.resolve_bases_for_requests`
находит base через Redis → `task:*` → SQLite-fallback. Отдельных правок
резолва не требуется — проверить в Шаге 7 по логам.

**Файл(ы):** `modules/worker/file_processor.py`.

**Ожидаемый результат:** после отправки файла СБ worker вызывает SOAP
`ProcessPayload` в 1С с пакетом результатов (включая `orderId`),
результат виден в логах.

**Как проверить:** код-ревью + живой smoke-тест в Шаге 7.

## Шаг 5. callback_base — ключ orderID в SOAP-payload

**Что делать:** в `modules/callback_base.py` в месте построения списка
для SOAP (цикл `for item in payload: ... base_to_payload.setdefault(base, []).append(item.model_dump())`):
если в `model_dump()` есть непустой `orderId` — переименовать ключ в `orderID`
(1С читает через `Стр.Свойство("orderID")`; эталон — `build_soap_payload`
в `test_upk_sb/main.py`: ключ `orderId` переименовывается, само поле не
дублируется). Для ci/vtb `orderId` отсутствует — поведение не меняется.

**Файл(ы):** `modules/callback_base.py`.

**Ожидаемый результат:** JSON, уходящий в `ProcessPayload`, для СБ-элемента
содержит `orderID` (не `orderId`).

**Как проверить:**
`python -c "from models.schemas import PayloadItem; d=PayloadItem(requestId='1', orderId='x').model_dump(); d['orderID']=d.pop('orderId') if d.get('orderId') else d.get('orderId'); print(d)"` — или прямой вызов хелпера после правки.

## Шаг 6. Маршрут-заглушка callback_sb_paid

**Что делать:** создать `routes/callback_sb_paid.py` по образцу
`routes/callback_sb.py`: `POST /callback_sb_paid`, тело — список объектов
(`orderId`, статус оплаты; контракт точный — ждём ТЗ СБ). Пока:
залогировать размер пакета и `requestId`/`orderId` через `logger`,
вернуть `{"status": "accepted", "count": N}`. В docstring — TODO:
ожидается ТЗ СБ (уведомление об изменении статуса оплаты,
`test_upk_sb/docs/sberbank_flow.md`, шаг 5; парный опрос —
`getOrderStatusExtended.do`). Зарегистрировать роутер в
`routes/__init__.py` (импорт + `app.include_router`).

**Файл(ы):** `routes/callback_sb_paid.py` (новый), `routes/__init__.py`.

**Ожидаемый результат:** маршрут отвечает 200, запросы логируются.

**Как проверить:** после рестарта dev-сервера
`curl -s -X POST localhost:<порт>/callback_sb_paid -H 'Content-Type: application/json' -d '[{"orderId":"x","status":"PAID"}]'`
(ожидаемо: `{"status":"accepted",...}`).

## Шаг 7. .env + живой smoke-тест на dev

**Что делать:**
1. В `/var/www/html/sbp_mq_dev/.env` дописать ключи СБ (файл в `.gitignore`,
   секреты не коммитятся): `SB_USERNAME`, `SB_PASSWORD`, `SB_RETURN_URL`,
   `SB_MERCHANT_LOGIN`, `SB_PAYMENT_SERVICE_IDS` — значения с боевого стенда
   `/var/www/html/test_upk_sb/.env` (те же данные, стенд проверен Борисом
   24.12.2026; `SB_BASE_URL` с стенда НЕ копировать — URL берётся из
   `TEST_MODE` в config).
2. Рестарт: `./sh_dev/restart_dev.sh`, затем `./sh_dev/restart_dev_workers.sh`.
3. Smoke-тест (по образцу `sh_dev/test_create_payload_mq.sh`):
   - создать `$SBP_ROOT4MQ/sb/zkh_azov/` (mkdir, chown user:user);
   - файл данных `7845.json` — список из 1–2 элементов формата
     `QRCodeRequestItem` (по образцу `test_upk_sb/payment_1197231.json`,
     но `requestId` тестовые числовые, например `999001`/`999002`,
     `amount` — тестовый, как на стенде `SB_AMOUNT=1900`,
     `retailer=IVC_47345283`, `qrTtl=129600`);
   - job-файл `$SBP_ROOT4MQ/jobs/sb@zkh_azov@998.json` (bank=sb,
     base=zkh_azov, job_id=998, files=[7845.json], total_requests=…);
   - `redis-cli -n $REDIS_DB DEL "lock:job:sb:zkh_azov:998"`;
   - `curl localhost:<порт>/create_payload_mq/sb/zkh_azov/998`.
4. Проверки по логам и файлам:
   - файл ушёл в `sended/`, job в `jobs/success/sb@zkh_azov@998.json`;
   - в логах `API банка SB` + ответ `register.do` (`errorCode=0`, `orderId`,
     `sbpPayload` — ссылка `https://qr.nspk.ru/...`);
   - эмуляция коллбэка: SOAP `ProcessPayload` в базу `zkh_azov`,
     ответ вида `zkh_azov ОК ...`;
   - в JSON, ушедшем в SOAP, ключ `orderID` (не `orderId`).
5. Если `register.do` отвечает ошибкой (например, нет прав на УПК у мерчанта) —
   зафиксировать в RESULT.md как ошибку шага с текстом ответа СБ.

**Файл(ы):** `.env` (локально, не в git), тестовые файлы в `$SBP_ROOT4MQ`.

**Ожидаемый результат:** полный цикл 1С-задание → register.do → SOAP в 1С
прошёл на dev без ручных вмешательств.

**Как проверить:** команды из п.3–4; `grep` по
`/var/www/html/sbp_mq_dev/logs/` (или `journalctl -u sbp_mq-dev-worker*`).

## Шаг 8. Документация + коммит

**Что делать:**
1. `docs/modules/api_bank_client.md`: раздел про `sb` — заменить
   «URL-заглушки, ждём ТЗ» на факт: `register.do`-флоу реализован по
   стенду test_upk_sb (ссылка на `test_upk_sb/docs/sberbank_flow.md`);
   `send_request_patch` (блокировка QR) и `callback_sb_paid` — ждут ТЗ СБ.
2. Коммит (только свои файлы, `.env` не трогать — он в .gitignore):
   `git add config.py models/schemas.py modules/api_bank_client/bank_sb.py
   modules/worker/file_processor.py modules/callback_base.py
   routes/callback_sb_paid.py routes/__init__.py
   certs/russian_trusted_root_ca.pem docs/PLAN.md docs/RESULT.md
   docs/modules/api_bank_client.md`
   Сообщение: `feat(sb): интеграция СБ ПШ register.do по результатам теста test_upk_sb`.
3. После правок .py — `sleep 2` и `lsp_diagnostics` по изменённым файлам.

**Файл(ы):** `docs/modules/api_bank_client.md`, git.

**Ожидаемый результат:** изменения закоммичены в ветку `dev`, документация актуальна.

**Как проверить:** `git status --short` (изменённых файлов интеграции в working tree нет),
`git log -1 --stat`.