# modules/api_bank_client/bank_sb.py
"""
Клиент для банка Сбербанк (SB).

Флоу — register.do (СБ ПШ, СБП/УПК). Эталон — проверенный боевой стенд
test_upk_sb (проверен 24.12.2026, docs/sberbank_flow.md там же):
элемент запроса (QRCodeRequestItem) маппится в тело register.do
(_build_register_payload), ответ errorCode=0 содержит orderId и
externalParams.sbpPayload — УПК-ссылку https://qr.nspk.ru/... для QR-кода.

Результаты по каждому запросу накапливаются в элементы формата
PayloadItem (+orderId): {requestId, qrPayload, errorMessage, orderId}.
Список уходит в эмуляцию коллбэка (file_processor → callback_base →
SOAP ProcessPayload в 1С), где orderId записывается в регистр
«СбпЗапрос» под ключом orderID.

⚠️ ВАЖНО: У Сбербанка нет пакетного режима (batch).
Запросы отправляются по одному. Чтобы избежать бана (429 Too Many Requests),
используется троттлинг: отправка пачками по 3 запроса с паузой в 1 секунду.

При фатальной ошибке (3 неудачных попытки подряд на один запрос)
выбрасывается FatalBankError, который прерывает обработку всего Job.

Ответ 429 Too Many Requests (лимит частоты СБ) — сигнал «повтори позже»:
ретраится с экспоненциальной паузой (2 сек, 4 сек), в отличие от прочих
4xx, которые фиксируются как ошибка запроса без повтора.
"""

import asyncio
import time
import uuid
import httpx
from typing import Dict, Any, Optional, Tuple, Union, List

import config
from modules.logger_config import logger, log_error_with_context
from modules.response_utils import create_response
from .base import BaseBankClient


class FatalBankError(Exception):
    """Исключение для аварийной остановки обработки Job."""
    pass


class BankSB(BaseBankClient):
    """Клиент для банка Сбербанк."""

    def __init__(self):
        super().__init__("sb")
        self.callback_url = config.CALLBACK_URLS.get("sb", "/callback_sb")
        # CA-бандл для TLS СБ: сертификат ecomtest.sberbank.ru подписан
        # РУЦ Минцифры — в системном бандле certifi его нет (бандл лежит
        # в certs/ репозитория). Пустой путь -> системный дефолт (True).
        ca_bundle = config.BANK_CONFIG.get("sb", {}).get("ca_bundle")
        self.verify_ssl = ca_bundle if ca_bundle else True
        # Специфичные заголовки для Сбербанка (если нужны)
        self.headers.update({
            "User-Agent": "SBP-Service/1.0"
        })

    def _build_register_payload(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Маппит элемент запроса (QRCodeRequestItem) в тело register.do.

        Маппинг (эталон test_upk_sb/main.py, docs/sberbank_flow.md, шаг 2):
          requestId   -> orderNumber (номер заказа в системе Партнёра;
                        для 1С обязан быть числовым)
          amount      -> amount (копейки, полная сумма запроса)
          qrTtl (мин) -> sessionTimeoutSecs (сек, ×60; максимум СБП — 90 дней;
                        если qrTtl нет — config.SB_QR_TTL_SECS из .env,
                        по умолчанию максимум СБП — 90 дней)
          redirectUrl -> returnUrl (редирект после оплаты)
          paymentPurpose -> description
          retailer    -> merchantLogin (логин дочернего мерчанта СБ, точка продаж)
          остальные ключи (persAcctIvc, persAcctGis, period, payerAddress,
                        serviceCode, ...) -> jsonParams (возвращаются в
                        merchantOrderParams статуса заказа)
        """
        request_id = str(item.get("requestId") or uuid.uuid4().hex)

        json_params: Dict[str, Any] = {
            "qrType": "DYNAMIC_QR_SBP",
            "sbp.scenario": "C2B",
        }
        if config.SB_PAYMENT_SERVICE_IDS:
            json_params["nspk.paymentServiceIdList"] = [
                s.strip()
                for s in config.SB_PAYMENT_SERVICE_IDS.split(",")
                if s.strip()
            ]
        # Все немаппинговые поля -> jsonParams (значения строками)
        mapped = {"amount", "qrTtl", "redirectUrl", "paymentPurpose", "retailer", "requestId"}
        for key, value in item.items():
            if key in mapped:
                continue
            json_params[key] = str(value)

        payload: Dict[str, Any] = {
            "userName": config.SB_USERNAME,
            "password": config.SB_PASSWORD,
            "orderNumber": request_id,
            "amount": int(item.get("amount", 0)),
            "currency": "643",  # ISO-4217 цифровой код RUB
            "returnUrl": str(item.get("redirectUrl") or config.SB_RETURN_URL),
            "description": str(item.get("paymentPurpose") or "Оплата заказа"),
            "jsonParams": json_params,
        }
        # TTL QR-кода: qrTtl из запроса (минуты, контракт 1С) приоритетнее;
        # иначе — настройка из конфига (по умолчанию максимум СБП — 90 дней).
        # Без sessionTimeoutSecs действует дефолт СБ (20 мин) — не годится.
        ttl_mins = item.get("qrTtl")
        if ttl_mins is not None:
            payload["sessionTimeoutSecs"] = int(ttl_mins) * 60
        else:
            payload["sessionTimeoutSecs"] = config.SB_QR_TTL_SECS
        # Логин дочернего мерчанта СБ (точка продаж): авторизация под
        # родительским userName/паролем; merchantLogin — дочерний мерчант.
        merchant_login = str(item.get("retailer") or config.SB_MERCHANT_LOGIN)
        if merchant_login:
            payload["merchantLogin"] = merchant_login
        return payload

    def _parse_register_result(self, request_id: str, resp_json: Dict[str, Any]) -> Dict[str, Any]:
        """Разбирает ответ register.do в запись PayloadItem (+orderId).

        Успех: errorCode == "0" -> orderId + externalParams.sbpPayload.
        Ошибка (errorCode != "0" или не заполнены обязательные поля) ->
        errorMessage; повтор такого запроса не требуется (ретраи только
        для сетевых ошибок и 5xx).
        """
        error_code = str(resp_json.get("errorCode", ""))
        if error_code != "0":
            message = (
                resp_json.get("errorMessage")
                or resp_json.get("error")
                or "неизвестная ошибка"
            )
            return {
                "requestId": request_id,
                "qrPayload": None,
                "errorMessage": f"errorCode={error_code}: {message}",
                "orderId": None,
            }

        order_id = resp_json.get("orderId")
        qr_link = (resp_json.get("externalParams") or {}).get("sbpPayload")

        error_message = None
        if not order_id:
            error_message = "в ответе шлюза нет orderId"
        elif not qr_link:
            error_message = (
                "externalParams.sbpPayload не вернулся — "
                "проверьте разрешения мерчанта на СБП/УПК"
            )

        return {
            "requestId": request_id,
            "qrPayload": qr_link,
            "errorMessage": error_message,
            "orderId": order_id,
        }

    async def send_request(
        self,
        data: Union[Dict[str, Any], list],
        context: Optional[str] = None,
    ) -> Tuple[Optional[httpx.Response], Optional[Dict[str, Any]]]:
        """
        Отправляет запросы в API register.do Сбербанка по одному.
        Формирует единый ответ, чтобы не ломать архитектуру воркера.
        """
        # --- НАСТРОЙКИ ТРОТТЛИНГА И РЕТРАЕВ ---
        BATCH_SIZE = 3
        BATCH_DELAY = 1.0
        MAX_RETRIES = 3
        RETRY_DELAY = 2.0
        # --------------------------------------

        items = data if isinstance(data, list) else [data]
        if not items:
            return None, create_response(
                status=config.STATUS["VALIDATION_ERROR"],
                error="Пустой список данных для отправки",
                context=context,
                data={"bank": self.bank_name}
            )

        client = await self._get_client()
        url = self._build_url(config.SB_REGISTER_PATH)
        ctx = f" ({context})" if context else ""

        aggregated_results: List[Dict[str, Any]] = []

        try:
            start_total = time.time()

            # Разбиваем на чанки и обрабатываем
            for i in range(0, len(items), BATCH_SIZE):
                chunk = items[i:i + BATCH_SIZE]

                for item in chunk:
                    success = False
                    last_error = None

                    if not isinstance(item, dict):
                        aggregated_results.append({
                            "requestId": "unknown",
                            "qrPayload": None,
                            "errorMessage": f"Некорректный элемент запроса: {type(item).__name__}",
                            "orderId": None,
                        })
                        continue

                    # Маппинг QRCodeRequestItem -> тело register.do
                    register_payload = self._build_register_payload(item)
                    req_id = register_payload["orderNumber"]

                    # Цикл ретраев для КАЖДОГО отдельного запроса
                    for attempt in range(1, MAX_RETRIES + 1):
                        try:
                            start_req = time.time()
                            response = await client.post(
                                url,
                                json=register_payload,
                                headers=self.headers,
                                timeout=self.timeout
                            )
                            elapsed = time.time() - start_req

                            # Если банк вернул 5xx, это тоже повод для ретрая
                            if response.status_code >= 500:
                                raise httpx.HTTPStatusError(
                                    f"Server error {response.status_code}",
                                    request=response.request,
                                    response=response
                                )

                            # 429 Too Many Requests — лимит частоты СБ:
                            # «повтори позже» → ретрай с экспоненциальной паузой
                            if response.status_code == 429:
                                raise httpx.HTTPStatusError(
                                    f"Rate limited (429): {response.text[:200]}",
                                    request=response.request,
                                    response=response
                                )

                            logger.debug(f"API банка SB POST {url} (reqId={req_id}) выполнен за {elapsed:.2f} сек{ctx}")

                            try:
                                resp_json = response.json()
                            except Exception:
                                resp_json = {"raw_text": response.text}

                            # Успех (200, 201, 202) — разбор результата register.do
                            if response.status_code in (200, 201, 202):
                                result = self._parse_register_result(req_id, resp_json)
                                aggregated_results.append(result)
                                if result["errorMessage"]:
                                    logger.warning(
                                        f"[{self.bank_name}] reqId={req_id}: {result['errorMessage']}"
                                    )
                                else:
                                    logger.info(
                                        f"[{self.bank_name}] reqId={req_id}: зарегистрирован, "
                                        f"orderId={result['orderId']}"
                                    )
                            else:
                                # 4xx ошибки (кроме 500) не ретраим, а сразу записываем как ошибку запроса
                                aggregated_results.append({
                                    "requestId": req_id,
                                    "qrPayload": None,
                                    "errorMessage": f"HTTP {response.status_code}",
                                    "orderId": None,
                                })
                                logger.error(
                                    f"[{self.bank_name}] reqId={req_id}: HTTP {response.status_code}, "
                                    f"ответ: {resp_json}"
                                )

                            success = True
                            break # Выходим из цикла ретраев

                        except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError) as e:
                            last_error = e
                            # Для 429 (лимит частоты СБ) — экспоненциальная пауза
                            # (2, 4 сек), для прочих ошибок — фиксированная RETRY_DELAY
                            delay = RETRY_DELAY
                            if (
                                isinstance(e, httpx.HTTPStatusError)
                                and e.response is not None
                                and e.response.status_code == 429
                            ):
                                delay = RETRY_DELAY * attempt
                                logger.warning(
                                    f"[{self.bank_name}] 429 Too Many Requests "
                                    f"для requestId={req_id}, пауза {delay} сек"
                                )
                            logger.warning(
                                f"[{self.bank_name}] Попытка {attempt}/{MAX_RETRIES} "
                                f"для requestId={req_id} упала: {e}"
                            )
                            if attempt < MAX_RETRIES:
                                await asyncio.sleep(delay)
                        except Exception as e:
                            # Другие ошибки (например, парсинг) — сразу прерываем
                            log_error_with_context(e, f"API банка {self.bank_name} POST error{ctx}")
                            raise FatalBankError(f"Неожиданная ошибка для requestId={req_id}: {e}")

                    # Если все попытки для текущего запроса провалились
                    if not success:
                        error_msg = f"RequestId {req_id} failed after {MAX_RETRIES} attempts: {last_error}"
                        logger.error(f"[{self.bank_name}] ❌ {error_msg}")
                        raise FatalBankError(error_msg)

                # Пауза после обработки пачки, чтобы не вылететь в бан
                if i + BATCH_SIZE < len(items):
                    logger.debug(f"Троттлинг Сбербанка: пауза {BATCH_DELAY} сек перед следующей пачкой...")
                    await asyncio.sleep(BATCH_DELAY)

            elapsed_total = time.time() - start_total
            logger.info(f"API банка SB обработал {len(items)} запросов за {elapsed_total:.2f} сек{ctx}")

            # Формируем фейковый httpx.Response с агрегированными данными.
            # Возвращаем 202, чтобы FileProcessor понял, что можно перемещать в sended.
            fake_response = httpx.Response(
                status_code=202,
                json=aggregated_results,
                request=httpx.Request("POST", url)
            )
            return fake_response, None

        except FatalBankError:
            # Пробрасываем наверх в FileProcessor для аварийной остановки Job
            raise
        except Exception as e:
            log_error_with_context(e, f"Критическая ошибка при отправке пачки в {self.bank_name}{ctx}")
            return None, create_response(
                status=config.STATUS["API_ERROR"],
                error=str(e),
                context=context,
                data={"bank": self.bank_name}
            )

    async def send_request_patch(
        self,
        data: Union[Dict[str, Any], list],
        endpoint: str = "",
        context: Optional[str] = None,
    ) -> Tuple[Optional[httpx.Response], Optional[Dict[str, Any]]]:
        """Отправляет PATCH-запрос в API Сбербанка (блокировка QR)."""
        client = await self._get_client()
        url = self._build_url(endpoint)
        ctx = f" ({context})" if context else ""

        try:
            start = time.time()
            response = await client.patch(
                url,
                json=data,
                headers=self.headers,
                timeout=self.timeout
            )
            elapsed = time.time() - start
            logger.debug(f"API банка SB PATCH {url} выполнен за {elapsed:.2f} сек{ctx}")
            return response, None

        except httpx.TimeoutException as e:
            log_error_with_context(e, f"API банка {self.bank_name} PATCH timeout{ctx}")
            return None, create_response(
                status=config.STATUS["API_TIMEOUT"],
                error=str(e),
                context=context,
                data={"bank": self.bank_name}
            )
        except httpx.ConnectError as e:
            log_error_with_context(e, f"API банка {self.bank_name} PATCH connect error{ctx}")
            return None, create_response(
                status=config.STATUS["API_CONNECTION_ERROR"],
                error=str(e),
                context=context,
                data={"bank": self.bank_name}
            )
        except Exception as e:
            log_error_with_context(e, f"API банка {self.bank_name} PATCH error{ctx}")
            return None, create_response(
                status=config.STATUS["API_ERROR"],
                error=str(e),
                context=context,
                data={"bank": self.bank_name}
            )

    def parse_response(self, response: httpx.Response) -> Dict[str, Any]:
        """Парсит агрегированный ответ Сбербанка."""
        try:
            data = response.json() if response.content else []
            if not isinstance(data, list):
                data = [data]

            return {
                "status": "success",
                "data": data,
                "count": len(data)
            }
        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
                "status_code": response.status_code
            }

    def get_callback_url(self) -> str:
        return self.callback_url