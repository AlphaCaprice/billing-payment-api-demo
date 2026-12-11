from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from billing_payment.db.payment_outbox import PaymentOutbox
from billing_payment.services.payment_outbox import publish_one
from billing_payment.services.payments import create_payment


pytestmark = pytest.mark.asyncio


async def payment_obj() -> UUID:
    payment = await create_payment(
        amount=Decimal('12.50'),
        currency='RUB',
        description='',
        metadata={},
        webhook_url='https://example.org/hook',
        idempotency_key=str(uuid4()),
    )
    return payment.payment_id


@pytest.mark.parametrize(('failures', 'delay'), [(0, 1), (1, 2), (6, 64), (9, 512), (10, 600), (100, 600)])
async def test_publish_one__unconfirmed__schedules_retry(
    *, sessions: async_sessionmaker[AsyncSession], mocker: MockerFixture, failures: int, delay: int
) -> None:
    """Проверяет корректность ретраев outbox и увеличение количества попыток и времени решедула"""
    # arrange
    payment_id = await payment_obj()
    now = datetime.now(UTC)
    send = mocker.AsyncMock(side_effect=TimeoutError)
    async with sessions.begin() as session:
        event = await session.get_one(PaymentOutbox, payment_id)
        event.failed_attempts = failures
    # act
    async with sessions() as session:
        assert await publish_one(session=session, send=send, now=now)
        assert not await publish_one(session=session, send=send, now=now)
        event = await session.get_one(PaymentOutbox, payment_id)
    # assert
    assert event.failed_attempts == failures + 1
    assert now + timedelta(seconds=delay) <= event.next_attempt_at <= datetime.now(UTC) + timedelta(seconds=delay)
    send.assert_awaited_once_with(payment_id)


async def test_publish_one__one_failure__another_event_stays_due(
    *, sessions: async_sessionmaker[AsyncSession], mocker: MockerFixture
) -> None:
    """Проверяет корректность обработки двух сообщений outbox, если rabbit был недоступен один раз"""
    # arrange
    first = await payment_obj()
    second = await payment_obj()
    send = mocker.AsyncMock(side_effect=[TimeoutError(), None])
    now = datetime.now(UTC)
    # act
    async with sessions() as session:
        assert await publish_one(session=session, send=send, now=now)
        assert await publish_one(session=session, send=send, now=now)
        # assert
        failed_id = send.await_args_list[0].args[0]
        acked_id = send.await_args_list[1].args[0]
        assert {failed_id, acked_id} == {first, second}
        assert await session.get(PaymentOutbox, failed_id) is not None
        assert await session.get(PaymentOutbox, acked_id) is None
