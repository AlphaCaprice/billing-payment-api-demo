from decimal import Decimal
from uuid import UUID

from pydantic import JsonValue

from billing_payment import db
from billing_payment.db import payment_outbox, payments
from billing_payment.db.payments import Payment


class DuplicatedPaymentError(Exception):
    pass


async def create_payment(
    *,
    amount: Decimal,
    currency: str,
    description: str,
    metadata: dict[str, JsonValue],
    webhook_url: str,
    idempotency_key: str,
) -> Payment:
    async with db.sessions.begin() as session:
        payment = await payments.insert_payment(
            session=session,
            amount=amount,
            currency=currency,
            description=description,
            metadata=metadata,
            webhook_url=webhook_url,
            idempotency_key=idempotency_key,
        )
        if payment is None:
            raise DuplicatedPaymentError
        payment_outbox.enqueue_payment(session=session, payment_id=payment.payment_id)
    return payment


async def get_payment(*, payment_id: UUID) -> Payment | None:
    async with db.sessions() as session:
        return await payments.get_payment(session=session, payment_id=payment_id)
