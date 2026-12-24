# routes/callback_sb_paid.py
"""
Уведомление Сбербанка об изменении статуса оплаты (СБ ПШ / СБП-УПК).

⚠️ ЗАГЛУШКА: точный контракт уведомления ожидается — ждём ТЗ СБ
(test_upk_sb/docs/sberbank_flow.md, шаг 5). Пока маршрут принимает пакет,
логирует его и отвечает 200. Парный опрос статуса заказа —
getOrderStatusExtended.do (config.SB_STATUS_PATH).
"""

from fastapi import APIRouter, Body

from modules.logger_config import logger, get_function_stack

router = APIRouter()


@router.post("/callback_sb_paid")
async def handle_callback_sb_paid(payload: list[dict] = Body(..., max_length=10000)):
    """Уведомление об изменении статуса оплаты от Сбербанка (заглушка)."""
    stack = get_function_stack()

    orders = [
        {
            "orderId": item.get("orderId"),
            "orderNumber": item.get("orderNumber"),
            "status": item.get("status"),
        }
        for item in payload
        if isinstance(item, dict)
    ]
    logger.info(
        f"[{stack}] [sb] callback_sb_paid: получен пакет на {len(payload)} уведомлений: {orders}"
    )

    # TODO (ТЗ СБ): разбор уведомления — сопоставление orderId/requestId
    # с регистром «СбпЗапрос», смена статуса оплаты в 1С.
    return {"status": "accepted", "count": len(payload)}