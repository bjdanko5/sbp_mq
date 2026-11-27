# PLAN — что делать

DS пишет сюда шаги по формату из docs/PROTOCOL.md §2.

---

## 2026-11-12 — Commit 059e8ed

### Сбербанк (BankSB)
- Пакетная отправка: пачки по 3 запроса, пауза 1 сек между пачками
- Ретраи: до 3 попыток на каждый requestId (пауза 2 сек)
- FatalBankError при провале всех попыток → Job в error → SOAP в 1С
- fake_response со статусом 202 для FileProcessor

### Мониторинг
- Отключено логирование в `bank_api.py` и `ws.py`
- BACKOFF_MAP изменён: 3→60с, 5→60с (было 600/1800)

### stop_payload
- Новый мультибанк endpoint: `/stop_payload/{bank}/{base}/{job_id}`
- Рекурсивный поиск Job-файла во всех подпапках `jobs/`

### DSH
- Добавлены скрипты `start-dsh.sh` и `trace-dsh.sh`