from datetime import UTC, datetime
from uuid import UUID

from billing_payment import db
from billing_payment.db.payments import get_payment, mark_webhook_delivered, record_payment_result
from billing_payment.services.gateway_emulator import call_payment_gateway
from billing_payment.webhook import send_webhook


class PaymentProcessingError(Exception): ...


async def process_payment(payment_id: UUID) -> None:
    """Доводит платёж до результата и фиксирует доставку webhook.

    Сохраняет результат до отправки вебхука. При повторной доставке шлюз
    использует тот же идентификатор платежа. Получатель вебхука может
    использовать этот идентификатор для распознавания дублей.

    Ожидается, что внешний платёжный шлюз идемпотентен в рамках одного и того же payment_id.
    При ретраях (и в целом гарантии at least once) он может быть вызван повторно с теми же данными.
    То же самое касается и клиентского вебхука. При ретраях он может быть вызван повторно,
    если метка об отправке вебхука не была сохранена.
    """
    async with db.sessions() as session:
        payment = await get_payment(session=session, payment_id=payment_id)
    if payment is None:
        raise PaymentProcessingError(f'Payment {payment_id} does not exist')

    if payment.status == 'pending':
        status = await call_payment_gateway(payment_id)
        async with db.sessions.begin() as session:
            payment = await record_payment_result(
                session=session,
                payment_id=payment_id,
                status=status,
                processed_at=datetime.now(UTC),
            )
        # если payment пустой, то значит он уже был обновлён параллельным процессом и можно остановить обработку
        if payment is None:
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
