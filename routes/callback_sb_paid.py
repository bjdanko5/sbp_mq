# routes/callback_sb_paid.py
"""
Уведомление Сбербанка об изменении статуса оплаты (СБ ПШ / СБП-УПК).

⚠️ ЗАГЛУШКА — НЕ РАЗВИВАЕТСЯ (решение 2027-01):
приём уведомления об оплате статуса и опрос getOrderStatusExtended.do
относятся к зоне ответственности проекта ivc_pay (платёжная страница),
не sbp_mq. Маршрут оставлен как пассивный протоколятор входящих пакетов
(лог для анализа контракта СБ) и отвечает 200 без обработки.
"""

import json

from fastapi import APIRouter, Body, Request

import config
from modules.logger_config import logger, get_function_stack, log_error_with_context

router = APIRouter()


def _summarize_item(item: dict) -> dict:
    """Короткая сводка по одному уведомлению — для INFO-лога."""
    return {
        "orderId": item.get("orderId"),
        "orderNumber": item.get("orderNumber"),
        "status": item.get("status"),
    }


@router.post("/callback_sb_paid")
async def handle_callback_sb_paid(request: Request, payload: list[dict] = Body(..., max_length=10000)):
    """Уведомление об изменении статуса оплаты от Сбербанка (заглушка).

    Логирует пришедший запрос максимально подробно: весь контракт ещё не
    утверждён, поэтому лог — источник данных для разработки обработки.
    """
    stack = get_function_stack()

    try:
        # === 1. Сырой запрос ===
        if config.DEBUG_VERBOSE:
            try:
                raw = await request.body()
                raw_text = raw.decode("utf-8", errors="replace")
                logger.debug(f"[{stack}] [sb_paid] Payload (raw): {raw_text}")
            except Exception as e:
                logger.warning(f"[{stack}] [sb_paid] Не удалось прочесть raw body: {e}")

        logger.info(
            f"[{stack}] [sb_paid] callback_sb_paid: получен пакет "
            f"на {len(payload)} уведомлений, content-type="
            f"{request.headers.get('content-type')}"
        )

        # === 2. Разбор и протоколирование каждого уведомления ===
        bad_items = []
        all_keys = set()
        summaries = []

        for idx, item in enumerate(payload):
            if not isinstance(item, dict):
                bad_items.append({"index": idx, "type": type(item).__name__, "value": repr(item)[:200]})
                continue

            # Фактические ключи уведомления — для выявления контракта ТЗ СБ
            keys = set(item.keys())
            all_keys |= keys

            summary = _summarize_item(item)
            summaries.append(summary)

            logger.info(
                f"[{stack}] [sb_paid] item[{idx}]: {summary} | keys={sorted(keys)}"
            )

            if config.DEBUG_VERBOSE:
                try:
                    item_json = json.dumps(item, ensure_ascii=False, default=str)
                    logger.debug(f"[{stack}] [sb_paid] item[{idx}] (full): {item_json}")
                except Exception as e:
                    logger.debug(f"[{stack}] [sb_paid] item[{idx}] repr: {item!r} (dump error: {e})")

        # === 3. Аномалии пакета ===
        if bad_items:
            logger.warning(
                f"[{stack}] [sb_paid] Невалидные элементы payload "
                f"({len(bad_items)} из {len(payload)}): {bad_items}"
            )

        expected_keys = {"orderId", "orderNumber", "status"}
        missing = {k for k in expected_keys if k not in all_keys}
        unknown = all_keys - expected_keys
        if missing:
            logger.warning(
                f"[{stack}] [sb_paid] В пакете отсутствуют ожидаемые поля: {sorted(missing)}"
            )
        if unknown:
            logger.info(
                f"[{stack}] [sb_paid] Обнаружены неизвестные поля контракта: "
                f"{sorted(unknown)} — зафиксировать в ТЗ СБ"
            )

        logger.info(
            f"[{stack}] [sb_paid] Итог: уведомлений={len(summaries)}, "
            f"ключи={sorted(all_keys)}, сводка={summaries}"
        )

        # TODO (ТЗ СБ): разбор уведомления — сопоставление orderId/orderNumber
        # с регистром «СбпЗапрос» (requestId ↔ orderId), смена статуса оплаты
        # в 1С (документ «ОплатаКвитанций», реквизит ИДКвитанции).
        # Парная сверка статуса: getOrderStatusExtended.do (config.SB_STATUS_PATH).
        return {"status": "accepted", "count": len(payload)}

    except Exception as e:
        # Контракт не утверждён: ошибку протоколируем, но СБ отвечаем 200,
        # чтобы не терять уведомление до разработки обработки.
        log_error_with_context(e, "handle_callback_sb_paid")
        return {"status": "accepted_with_error", "count": len(payload) if isinstance(payload, list) else 0}