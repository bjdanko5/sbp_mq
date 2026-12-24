# -*- coding: utf-8 -*-
"""
CHECK_KG.py — Эталонный граф знаний (KG) для проекта sbp_mq.
Содержит только бизнес-логику, инфраструктуру и архитектурные инварианты.
Файлы, роуты, метрики строк, классы и docstrings собираются автоматически в sync_kg.py.
"""

# ============================================================
# ГЛОБАЛЬНЫЕ СВОЙСТВА ПРОЕКТА И ИНФРАСТРУКТУРА
# ============================================================
GLOBAL_PROPS = [
    ("sbp_mq", "runs_on", "Python"),
    ("sbp_mq", "runs_on", "systemd"),
    ("sbp_mq", "uses_web_framework", "FastAPI"),
    ("sbp_mq", "uses_lifespan", "uvicorn lifespan"),
    ("sbp_mq", "uses_broker", "RabbitMQ"),
    ("sbp_mq", "uses_cache", "Redis"),
    ("sbp_mq", "uses_database", "SQLite"),
    ("sbp_mq", "uses_async", "aio-pika"),
    ("sbp_mq", "uses_async", "async redis"),
    ("sbp_mq", "uses_http_client", "httpx"),
    ("sbp_mq", "uses_http_client", "requests"),
    ("sbp_mq", "uses_websocket", "websockets"),
    ("sbp_mq", "uses_soap_client", "zeep"),
    ("sbp_mq", "uses_lxml", "SOAP parsing"),
    ("sbp_mq", "has_two_environments", "DEV + PROD (git worktree)"),
    ("sbp_mq", "dev_port", "8512"),
    ("sbp_mq", "prod_port", "8510"),
    ("sbp_mq", "dev_redis_db", "1"),
    ("sbp_mq", "prod_redis_db", "0"),
    ("sbp_mq", "dev_rabbitmq_queue", "sbp_mq_dev_queue"),
    ("sbp_mq", "prod_rabbitmq_queue", "sbp_mq_queue"),
    ("sbp_mq", "uses_pollers", "2 pollers (monitor + bank_api)"),
    ("sbp_mq", "uses_workers", "3 dev / 4 prod"),
    ("sbp_mq", "stores_jobs_in", "filesystem (/sbp/mq/jobs/)"),
    ("sbp_mq", "stores_history_in", "SQLite (requests.db)"),
    ("sbp_mq", "stores_state_in", "Redis (req:* -> task_id)"),
    ("sbp_mq", "generates", "QR-коды СБП"),
    ("sbp_mq", "processes", "callback'и от банков"),
    ("sbp_mq", "monitors", "WebSocket + HTTP dashboard"),
    ("sbp_mq", "connects_to_bank", "Центринвест (ci)"),
    ("sbp_mq", "connects_to_bank", "Сбербанк (sb)"),
    ("sbp_mq", "connects_to_bank", "ВТБ (vtb)"),
    ("sbp_mq", "sends_soap_to", "1С (WebLK)"),
    ("sbp_mq", "uses_ssl_verification", "False (self-signed CI cert)"),
    ("sbp_mq", "uses_mockapi", "local /mockapi/qr-code (TEST_MODE)"),
    ("sbp_mq", "payment_status_handling", "вне sbp_mq: приём коллбэка оплаты + поллинг getOrderStatusExtended.do — проект ivc_pay (платёжная страница); решение 24.12.2026"),
    ("sbp_mq", "uses_tcp_check", "10.0.245.20:443"),
    ("sbp_mq", "uses_docs_render", "markdown-it-py"),
    ("sbp_mq", "uses_debugger", "debugpy"),

    # ЛОГГЕРЫ
    ("logger_main", "writes_to_file", "logs/{LOG_NAME}.log"),
    ("logger_main", "writes_to_stdout", "console_handler"),
    ("logger_main", "rotates_files", "1MB x 2 files"),
    ("logger_main", "default_log_name", "sbp"),
    ("logger_errors", "writes_to_file", "logs/{LOG_NAME}_errors.log"),
    ("logger_errors", "level", "ERROR"),
    ("logger_aggregated", "writes_to_file", "logs/all.log"),
    ("logger_aggregated", "purpose", "ключевые события всех воркеров и сервера"),
    ("logger_config_module", "provides_loggers", "logger, error_logger, aggregated_logger"),
    ("logger_main", "env_variable_log_dir", "LOG_DIR"),
    ("logger_main", "env_variable_log_name", "LOG_NAME"),
]

# ============================================================
# БИЗНЕС-ЛОГИКА И АРХИТЕКТУРА МОДУЛЕЙ
# (Файлы и метрики подтягиваются из modules/<name>/*.py автоматически)
# ============================================================
MODULES_KG = {
    "job_manager": [
        ("job_manager", "part_of", "sbp_mq"),
        ("job_manager", "manages", "Job-файлы"),
        ("job_manager", "file_format", "{bank}@{base}@{job_id}.json"),
        ("job_manager", "stores_jobs_in", "filesystem (/sbp/mq/jobs/)"),
        ("job_manager", "consumes_jobs_from", "1С (WebLK)"),
        ("job_manager", "feeds", "worker"),
        ("job_manager", "monitored_by", "monitor"),
        ("job_manager", "job_status_values", "pending, processing, success, error"),
        ("job_manager", "success_dir", "/sbp/mq/jobs/success/"),
        ("job_manager", "error_dir", "/sbp/mq/jobs/error/"),
        ("job_manager", "design_pattern", "thin facade"),
    ],
    "api_bank_client": [
        ("api_bank_client", "part_of", "sbp_mq"),
        ("api_bank_client", "manages", "API-клиенты банков"),
        ("api_bank_client", "design_pattern", "Strategy + Factory"),
        ("api_bank_client", "supports_banks", "ci, sb, vtb"),
        ("api_bank_client", "supports_http_methods", "POST + PATCH + GET (legacy)"),
        ("api_bank_client", "called_by", "worker (через create_bank_client)"),
        ("api_bank_client", "called_by", "routes (create_payload, stop_payload, get_payload)"),
        ("api_bank_client", "bank_ci_status", "Центринвест — полностью работает (httpx POST/PATCH + timeout)"),
        ("api_bank_client", "bank_sb_status", "Сбербанк — интеграция СБ ПШ register.do завершена 24.12.2026 (боевой прогон job sb@zkh_azov@1681: 35/35 QR + 1С «ОК 35» на epay)"),
        ("api_bank_client", "bank_sb_url", "https://epay.sberbank.ru — без TEST_MODE (ecomtest не принимает боевую учётку, errorCode=5 «Доступ запрещен»)"),
        ("api_bank_client", "bank_sb_flow", "register.do → errorCode=0 → orderId + externalParams.sbpPayload (УПК-ссылка qr.nspk.ru)"),
        ("api_bank_client", "bank_sb_mapping", "requestId→orderNumber, retailer→merchantLogin, qrTtl×60→sessionTimeoutSecs (без qrTtl — SB_QR_TTL_SECS из конфига, дефолт 90 дней), redirectUrl→returnUrl, paymentPurpose→description, остальные поля→jsonParams"),
        ("api_bank_client", "bank_sb_throttling", "пачки по 3 + пауза 1с ≈ 6000 QR/час (латентность ~0.27с/запрос; методы ускорения — ждут доп. информации от СБ)"),
        ("api_bank_client", "bank_sb_429_retry", "429 Too Many Requests ретраится с экспоненциальной паузой (2с, 4с); прочие 4xx — без ретрая"),
        ("api_bank_client", "bank_sb_credentials_env", "SB_USERNAME/SB_PASSWORD/SB_RETURN_URL/SB_MERCHANT_LOGIN/SB_PAYMENT_SERVICE_IDS/SB_CA_BUNDLE (.env, gitignore)"),
        ("api_bank_client", "bank_sb_callback_emulation", "у СБ нет пакетного коллбэка — file_processor после отправки файла вызывает callback_base.handle_callback_for_bank('sb') → SOAP ProcessPayload (ключ orderID)"),
        ("api_bank_client", "bank_sb_paid_stub", "/callback_sb_paid — пассивный протоколятор контракта СБ (решение 24.12.2026): приём уведомления об оплате и поллинг getOrderStatusExtended.do — зона проекта ivc_pay (платёжная страница), в sbp_mq не реализуются)"),
        ("api_bank_client", "bank_vtb_status", "ВТБ — в разработке"),
        ("api_bank_client", "bank_sb_throws", "FatalBankError (прерывает Job)"),
        ("api_bank_client", "legacy_api_bank", "глобальный экземпляр APIBankClient()"),
    ],
    "monitor": [
        ("monitor", "part_of", "sbp_mq"),
        ("monitor", "manages", "мониторинг активных и завершённых задач"),
        ("monitor", "design_pattern", "separation of concerns (data + render + ws)"),
        ("monitor", "uses_redis_keys", "progress:* и task:* ключи"),
        ("monitor", "feeds", "routes/monitor.py (REST + WebSocket endpoints)"),
        ("monitor", "monitored_by", "job_manager (через Redis keys)"),
        ("monitor", "bank_api_interval", "5 мин (с jitter и backoff)"),
        ("monitor", "bank_api_method", "TCP connect (без HTTP-запросов)"),
        ("monitor", "bank_api_backoff", "10/30 мин при 3/5 ошибках"),
    ],
    "mq_client": [
        ("mq_client", "part_of", "sbp_mq"),
        ("mq_client", "manages", "RabbitMQ + Redis взаимодействие"),
        ("mq_client", "design_pattern", "Facade + Composite (MQClient обёртка)"),
        ("mq_client", "publishes_to", "RabbitMQ queue (config.RABBITMQ_QUEUE)"),
        ("mq_client", "stores_in_redis", "task:{task_id} (полный результат)"),
        ("mq_client", "stores_in_redis", "progress:{task_id} (краткий прогресс)"),
        ("mq_client", "stores_in_redis", "lock:{file_path} (блокировка файла)"),
        ("mq_client", "stores_in_redis", "processed:{file_path} (отмеченный файл)"),
        ("mq_client", "message_delivery_mode", "PERSISTENT"),
        ("mq_client", "message_content_type", "application/json"),
        ("mq_client", "called_by", "worker (save_result, save_progress, lock_file)"),
        ("mq_client", "called_by", "monitor (get_monitor_data из Redis)"),
        ("mq_client", "global_instance", "mq_client (экземпляр MQClient)"),
    ],
    "worker": [
        ("worker", "part_of", "sbp_mq"),
        ("worker", "manages", "обработку Job-задач из RabbitMQ"),
        ("worker", "design_pattern", "thin facade + pipeline (consumer -> job -> file)"),
        ("worker", "handles_graceful_shutdown", "SIGTERM -> request_shutdown -> controlled abort"),
        ("worker", "abort_steps", "move_to_error -> save_result -> delete_progress -> soap_notify -> nack"),
        ("worker", "called_by", "sbp.py (poller запускает worker.start())"),
        ("worker", "processes", "Job-задачи из RabbitMQ (bank + base + job_id + files)"),
        ("worker", "sb_callback_emulation", "после 202→sended для банка sb: PayloadItem[] (+orderId) → callback_base → SOAP в 1С; ошибка эмуляции не переводит файл в error"),
        ("worker", "sb_base_resolution", "резолв base для СБ-эмуляции: task:* → fallback progress:* (task:{task_id} пишется только в конце Job, эмуляция идёт во время обработки)"),
    ],
}

# ============================================================
# ГРУППЫ СКРИПТОВ
# ============================================================
SCRIPTS = {
    "sh_common": {"description": "общие скрипты (backup, restore, env)", "kg": []},
    "sh_dev": {"description": "скрипты DEV-окружения", "kg": []},
    "sh_prod": {"description": "скрипты PROD-окружения (deploy, restart, status)", "kg": []},
}
