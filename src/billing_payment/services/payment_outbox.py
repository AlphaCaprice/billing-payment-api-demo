import asyncio
import logging
import os
from asyncio import sleep
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from billing_payment.db.payment_outbox import get_event
from billing_payment.rabbitmq import create_broker
from billing_payment.rabbitmq.producer import send_payment


logger: logging.Logger = logging.getLogger(__name__)
POLL_INTERVAL: float = 1


async def publish_one(*, session: AsyncSession, send: Callable[[UUID], Awaitable[None]], now: datetime) -> bool:
    """Удаляет событие из outbox таблицы после подтверждения или сохраняет время повтора.
    Возвращает False, если готовой записи нет.
    """
    async with session.begin():
        event = await get_event(session=session, event_till=now)
        if event is None:
            return False

        try:
            await send(event.payment_id)
        except Exception:
            logger.exception('Could not confirm publication for payment %s', event.payment_id)
            delay = min(2 ** min(event.failed_attempts, 10), 600)
            # SQLAlchemy сохраняет оба поля одним UPDATE при завершении транзакции.
            event.failed_attempts += 1
            event.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
        else:
            await session.delete(event)
    return True


async def publish_forever(
    *, session_factory: async_sessionmaker[AsyncSession], send: Callable[[UUID], Awaitable[None]]
) -> None:
    while True:
        async with session_factory() as session:
            try:
                processed = await publish_one(session=session, send=send, now=datetime.now(UTC))
            except SQLAlchemyError:
                logger.exception('Could not process the payment outbox transaction')
                processed = False
        if not processed:
            await sleep(POLL_INTERVAL)


async def main() -> None:
    """Запускает публикатор outbox. При ошибке публикации запись остаётся до следующей попытки."""
    broker = create_broker(os.environ['RABBITMQ_URL'])
    engine = create_async_engine(os.environ['DATABASE_URL'])

    async def send(payment_id: UUID) -> None:
        await send_payment(payment_id=payment_id, broker=broker)

    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(engine.dispose)
        await cleanup.enter_async_context(broker)
        await publish_forever(session_factory=async_sessionmaker(engine), send=send)


if __name__ == '__main__':
    asyncio.run(main())
