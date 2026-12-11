from datetime import UTC, datetime
from uuid import UUID

from billing_payment import db
from billing_payment.db.payments import get_payment, lock_pending_payment, mark_webhook_delivered
from billing_payment.services.gateway_emulator import call_payment_gateway
from billing_payment.webhook import send_webhook


class PaymentProcessingError(Exception): ...


async def process_payment(payment_id: UUID) -> None:
    """Доводит платёж до результата и фиксирует доставку webhook.

    Сохраняет результат до отправки вебхука. При повторной доставке шлюз
    использует тот же идентификатор платежа. Получатель вебхука может
    использовать этот идентификатор для распознавания дублей.

    На время вызова шлюза строка платежа заблокирована, поэтому параллельный дубль события
    шлюз не вызывает и завершается без вебхука. Транзакция и соединение с БД при этом заняты
    до ответа шлюза.

    Ожидается, что внешний платёжный шлюз идемпотентен в рамках одного и того же payment_id.
    Если обработчик упадёт после ответа шлюза, но до сохранения результата, при повторной
    доставке шлюз будет вызван ещё раз с теми же данными.
    То же самое касается и клиентского вебхука. При ретраях он может быть вызван повторно,
    если метка об отправке вебхука не была сохранена.
    """
    async with db.sessions.begin() as session:
        # блокировка строки держится до конца транзакции, поэтому шлюз вызывается внутри неё
        locked = await lock_pending_payment(session=session, payment_id=payment_id)
        if locked is not None:
            locked.status = await call_payment_gateway(payment_id)
            locked.processed_at = datetime.now(UTC)

    async with db.sessions() as session:
        payment = await get_payment(session=session, payment_id=payment_id)
    if payment is None:
        raise PaymentProcessingError(f'Payment {payment_id} does not exist')
    # если статус не изменился, это значит что платёж держит другой процесс.
    # здесь можно закончить обработку
    if payment.status == 'pending':
        return

    if payment.webhook_delivered_at is not None:
        return
    # дополнительная проверка, для гарантии наличия processed_at у payment
    if payment.processed_at is None:
        raise PaymentProcessingError(f'Payment {payment_id} has no saved result')

    await send_webhook(
        url=payment.webhook_url,
        payment_id=payment_id,
        status=payment.status,
        processed_at=payment.processed_at,
    )
    async with db.sessions.begin() as session:
        await mark_webhook_delivered(session=session, payment_id=payment_id, delivered_at=datetime.now(UTC))
