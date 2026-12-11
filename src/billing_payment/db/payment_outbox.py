from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from billing_payment.db import Base


class PaymentOutbox(Base):
    __tablename__ = 'payment_outbox'

    payment_id: Mapped[UUID] = mapped_column(ForeignKey('payments.payment_id'), primary_key=True)
    failed_attempts: Mapped[int] = mapped_column(server_default=text('0'))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


def enqueue_payment(*, session: AsyncSession, payment_id: UUID) -> None:
    session.add(PaymentOutbox(payment_id=payment_id))


async def get_event(*, session: AsyncSession, event_till: datetime) -> PaymentOutbox | None:
    """Извлекает одну запись из очереди с блокировкой для других процессов"""
    statement = (
        select(PaymentOutbox)
        .where(PaymentOutbox.next_attempt_at <= event_till)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    return await session.scalar(statement)
