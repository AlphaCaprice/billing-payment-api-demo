from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import CheckConstraint, DateTime, Numeric, Text, func, select, update
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from billing_payment.db import Base


class Payment(Base):
    __tablename__ = 'payments'
    __table_args__ = (
        CheckConstraint("currency IN ('RUB','USD','EUR')"),
        CheckConstraint("status IN ('pending','succeeded','failed')"),
        CheckConstraint('amount > 0'),
    )

    payment_id: Mapped[UUID] = mapped_column(primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    payment_metadata: Mapped[dict[str, JsonValue]] = mapped_column('metadata', JSONB)
    status: Mapped[str] = mapped_column(Text, server_default='pending')
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    webhook_url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    webhook_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


async def insert_payment(
    *,
    session: AsyncSession,
    amount: Decimal,
    currency: str,
    description: str,
    metadata: dict[str, JsonValue],
    webhook_url: str,
    idempotency_key: str,
) -> Payment | None:
    payment_id = uuid4()
    statement = (
        insert(Payment)
        .values(
            amount=amount,
            currency=currency,
            description=description,
            payment_metadata=metadata,
            webhook_url=webhook_url,
            payment_id=payment_id,
            idempotency_key=idempotency_key,
        )
        .on_conflict_do_nothing(index_elements=[Payment.idempotency_key])
        .returning(Payment)
    )
    return (await session.scalars(statement)).one_or_none()


async def get_payment(*, session: AsyncSession, payment_id: UUID) -> Payment | None:
    return await session.get(Payment, payment_id)


async def lock_pending_payment(*, session: AsyncSession, payment_id: UUID) -> Payment | None:
    """Блокирует строку необработанного платежа до конца транзакции.
    Возвращает None, если платёж уже обработан или его держит другой обработчик.
    """
    return await session.scalar(
        select(Payment)
        .where(Payment.payment_id == payment_id, Payment.status == 'pending')
        .with_for_update(skip_locked=True)
    )


async def mark_webhook_delivered(*, session: AsyncSession, payment_id: UUID, delivered_at: datetime) -> None:
    await session.execute(
        update(Payment).where(Payment.payment_id == payment_id).values(webhook_delivered_at=delivered_at)
    )
