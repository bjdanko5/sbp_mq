# Основной рабочий цикл sbp_mq

## Архитектура

```
1С (внешняя система)
  |  HTTP GET /create_payload_mq/{bank}/{base}/{job_id}
  v
sbp.py (FastAPI - HTTP-сервер)
  +-- RabbitMQ (aio_pika consumer)
  +-- Worker (systemd, отдельный процесс)
  |   +-- Consumer -> JobProcessor -> FileProcessor
  |   +-- MQ Client, Job Manager, Bank Client
  +-- Redis (прогресс, req:*->task_id, lock)
  +-- SQLite (сохранённые запросы)
  +-- Monitor Poller (bank stats, queue depth)
  +-- Bank API Poller
```

## Фаза 1: Инициализация (sbp.py - lifespan)

**startup:**
1. `mq_client.connect()` - подключение к RabbitMQ
2. `request_storage.connect()` - подключение к Redis
3. `callback_stats.connect()` - подключение к Redis (статистика)
4. Запуск `monitor_poller()` - фоновый опрос статистики банков
5. Запуск `bank_api_poller()` - фоновый опрос API банков
6. `register_routes(app)` - регистрация всех HTTP-роутов

**shutdown:**
1. `stop_event.set()` - остановка poller'ов
2. `mq_client.close()` - закрытие RabbitMQ
3. `request_storage.close()` - закрытие Redis
4. `callback_stats.close()` - закрытие callback_stats
5. `worker.stop()` - остановка worker

## Фаза 2: Запуск Job (1С -> FastAPI -> RabbitMQ)

```
1С кладёт файлы в requests/{bank}/{base}/
  -> GET /create_payload_mq/{bank}/{base}/{job_id}
  -> Проверки: банк существует, статус Job, lock, файлы существуют
  -> Блокировка Job (Redis lock, TTL 3600)
  -> Публикация в RabbitMQ (publish_job) -> task_id
  -> Ответ 1С: task_id, bank, base, job_id, files_count, total_requests
```

## Фаза 3: Обработка Worker'ом (RabbitMQ -> Банк)

```
Worker (systemd, отдельный процесс)
  -> mq_client.connect()
  -> worker.start() -> consume_loop()
  -> process_message(message):
    +-- Парсинг JSON: bank, base, job_id, files, task_id
    +-- job_processor.process_job():
    |   +-- Для каждого файла:
    |   |   +-- file_processor.process_file():
    |   |   |   +-- Перемещение файла в processing/
    |   |   |   +-- Чтение JSON
    |   |   |   +-- Сохранение в SQLite (db.save_all_requests_from_json)
    |   |   |   +-- Сохранение req:{id} -> task_id в Redis
    |   |   |   +-- client.send_request(json_packet)
    |   |   |   |   +-- BankSB: чанки по 3, ретраи 3x, пауза 1с
    |   |   |   |   +-- BankVTB: аналогично
    |   |   |   |   +-- BankCI: аналогично
    |   |   |   |   -> Ответ 202 (успех) или ошибка
    |   |   |   +-- Если 202 -> перемещение в sended/
    |   |   |   +-- Если ошибка -> возврат status="error"
    |   |   +-- Сохранение прогресса в Redis (после каждого файла)
    |   |   +-- При FatalBankError -> break (прерывание Job)
    |   +-- Финальный статус: completed / error
    +-- mq_client.save_result(task_id, result)  - сохранение в Redis
    +-- mq_client.delete_progress(task_id)      - удаление прогресса
    +-- Если status != "completed":
    |   +-- soap_notify(bank, base, job_id, result) - уведомление 1С
    +-- Если completed -> move_to_success(bank, base, job_id)
    +-- Если error     -> move_to_error(bank, base, job_id)
    +-- message.ack() - подтверждение обработки
```

## Фаза 4: Callback от банка (банк -> FastAPI)

```
Банк POST /callback_sb (или /callback, /callback_vtb)
  -> handle_callback_for_bank("sb", payload)
  -> Поиск task_id по reqId в Redis (req:{id} -> task_id)
  -> Если не найден в Redis -> поиск в SQLite
  -> Обновление статуса в Redis
  -> Обновление callback_stats
  -> Возврат 200 OK
```

## Фаза 5: Stop-payload (блокировка QR)

```
1С кладёт stop/{job_id}.json
  -> GET /stop_payload/{bank}/{base}/{job_id}
  -> Чтение stop-файла
  -> Поиск job-файла в jobs/{success,error}/
  -> Формирование запроса на блокировку
  -> PATCH /qr-code/block (или прямой вызов API банка)
  -> Перемещение в stoped/
```

## Фаза 6: Мониторинг (фоновые poller'ы)

```
monitor_poller():
  +-- Опрос callback_stats (Redis)
  +-- Опрос глубины очереди RabbitMQ
  +-- Обновление /monitor/data

bank_api_poller():
  +-- Опрос API банков (health check)
  +-- Обновление статуса банков
```

## Ключевые точки отказа

| Событие | Действие |
|---------|----------|
| 5xx от банка | Ретрай (до 3 раз, пауза 2с) |
| 4xx от банка | Запись как ошибка (без ретрая) |
| FatalBankError (3 провала) | Прерывание Job, move_to_error, SOAP-уведомление |
| SIGTERM/SIGINT | Controlled abort: move_to_error -> save_result -> soap_notify -> nack |
| JSON decode error | nack(requeue=False), move_to_error |
| Callback не нашёл task_id | Fallback на SQLite |

## Поток данных (файлы)

```
requests/{bank}/{base}/
  +-- file1.json    <- 1С кладёт сюда
  +-- file2.json
  +-- {job_id}.json <- Job-файл

processing/{bank}/{base}/
  +-- file1.json    <- Worker обрабатывает

sended/{bank}/{base}/
  +-- file1.json    <- Успешно отправлен

jobs/{bank}/{base}/{job_id}/
  +-- success/      <- Успешно завершённый Job
  +-- error/        <- Job с ошибками
```
