import asyncio
import json
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from faststream.rabbit.message import RabbitMessage
from pytest_mock import MockerFixture
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from billing_payment import webhook
from billing_payment.rabbitmq import create_broker
from billing_payment.rabbitmq.consumer import handle_payment, make_consumer
from billing_payment.rabbitmq.producer import send_payment
from billing_payment.services import gateway_emulator as gateway, payment_processing
from billing_payment.services.payments import create_payment, get_payment


pytestmark = pytest.mark.asyncio


async def payment_obj(*, webhook_url: str = 'https://example.org/hook') -> UUID:
    payment = await create_payment(
        amount=Decimal('12.50'),
        currency='RUB',
        description='',
        metadata={},
        webhook_url=webhook_url,
        idempotency_key=str(uuid4()),
    )
    return payment.payment_id


async def test_process_payment__result_write_failed__repeats_same_charge_key(
    *, sessions: async_sessionmaker[AsyncSession], mocker: MockerFixture
) -> None:
    # arrange
    """Проверяет повторный вызов шлюза с тем же UUID, если результат не удалось сохранить."""
    payment_id = await payment_obj()
    charge = mocker.patch.object(payment_processing, 'call_payment_gateway', return_value='succeeded')
    notify = mocker.patch.object(payment_processing, 'send_webhook')
    async with sessions.begin() as session:
        await session.execute(text('ALTER TABLE payments ADD CONSTRAINT force_pending CHECK (processed_at IS NULL)'))

    # act
    with pytest.raises(IntegrityError):
        await payment_processing.process_payment(payment_id)
    # assert
    notify.assert_not_awaited()

    async with sessions.begin() as session:
        await session.execute(text('ALTER TABLE payments DROP CONSTRAINT force_pending'))
    await payment_processing.process_payment(payment_id)
    assert charge.await_args_list == [mocker.call(payment_id), mocker.call(payment_id)]
    notify.assert_awaited_once()


async def test_process_payment__delivery_mark_failed__resends_same_webhook(
    *, sessions: async_sessionmaker[AsyncSession], mocker: MockerFixture
) -> None:
    # arrange
    """Проверяет повторную отправку того же вебхука без вызова шлюза после ошибки записи отметки."""
    payment_id = await payment_obj()
    charge = mocker.patch.object(payment_processing, 'call_payment_gateway', return_value='succeeded')
    notify = mocker.patch.object(payment_processing, 'send_webhook')
    async with sessions.begin() as session:
        await session.execute(
            text('ALTER TABLE payments ADD CONSTRAINT force_undelivered CHECK (webhook_delivered_at IS NULL)')
        )

    # act
    with pytest.raises(IntegrityError):
        await payment_processing.process_payment(payment_id)

    async with sessions.begin() as session:
        await session.execute(text('ALTER TABLE payments DROP CONSTRAINT force_undelivered'))
    await payment_processing.process_payment(payment_id)
    # assert
    charge.assert_awaited_once_with(payment_id)
    assert notify.await_count == 2
    assert notify.await_args_list[0] == notify.await_args_list[1]


async def test_process_payment__duplicate_during_gateway_call__charges_once(
    *, sessions: async_sessionmaker[AsyncSession], mocker: MockerFixture
) -> None:
    """Проверяет, что дубль события не вызывает шлюз, пока первый обработчик ждёт его ответа."""
    # arrange
    payment_id = await payment_obj()
    gateway_entered = asyncio.Event()
    gateway_released = asyncio.Event()
    charges: list[UUID] = []

    async def charge(charged_payment_id: UUID) -> str:
        charges.append(charged_payment_id)
        if len(charges) == 1:
            gateway_entered.set()
            await gateway_released.wait()
        return 'succeeded'

    mocker.patch.object(payment_processing, 'call_payment_gateway', charge)
    notify = mocker.patch.object(payment_processing, 'send_webhook')

    # act
    first = asyncio.create_task(payment_processing.process_payment(payment_id))
    await asyncio.wait_for(gateway_entered.wait(), timeout=5)
    await payment_processing.process_payment(payment_id)
    notified_by_duplicate = notify.await_count
    gateway_released.set()
    await asyncio.wait_for(first, timeout=5)

    # assert
    assert charges == [payment_id]
    assert notified_by_duplicate == 0
    notify.assert_awaited_once()
    payment = await get_payment(payment_id=payment_id)
    assert payment is not None
    assert payment.status == 'succeeded'
    assert payment.webhook_delivered_at is not None


@pytest.mark.parametrize('failed_status', [302, 500, None])
async def test_consumer__failed_webhook__rejects_then_acks(
    *, sessions: async_sessionmaker[AsyncSession], mocker: MockerFixture, rabbitmq_url: str, failed_status: int | None
) -> None:
    """Проверяет, что RabbitMQ повторяет доставку после ошибки вебхука и получает ACK после успеха."""
    # arrange
    acknowledged = asyncio.Event()
    redeliveries: list[bool] = []
    real_ack = RabbitMessage.ack

    async def ack(message: RabbitMessage) -> None:
        await real_ack(message)
        redeliveries.append(message.raw_message.redelivered)
        acknowledged.set()

    responses = iter([failed_status, 204])
    payloads: list[dict[str, str]] = []

    async def receive(request: web.Request) -> web.Response:
        payloads.append(await request.json())
        status = next(responses)
        if status is None:
            await asyncio.sleep(0.5)
            return web.Response(status=200)
        return web.Response(status=status, headers={'Location': '/unexpected-redirect'})

    async def redirected(_request: web.Request) -> web.Response:
        return web.Response(status=204)

    receiver = web.Application()
    receiver.router.add_post('/hook', receive)
    receiver.router.add_get('/unexpected-redirect', redirected)
    mocker.patch.object(webhook, 'WEBHOOK_TIMEOUT', 0.1)
    mocker.patch.object(RabbitMessage, 'ack', ack)
    gateway_sleep = mocker.patch.object(gateway, 'sleep')
    broker = create_broker(rabbitmq_url)
    make_consumer(broker)

    # act
    async with TestServer(receiver) as server, broker:
        payment_id = await payment_obj(webhook_url=str(server.make_url('/hook')))
        await broker.start()
        await send_payment(payment_id=payment_id, broker=broker)
        await asyncio.wait_for(acknowledged.wait(), timeout=10)

    # assert
    payment = await get_payment(payment_id=payment_id)
    assert payment is not None
    assert payment.webhook_delivered_at is not None
    assert redeliveries == [True]
    assert len(payloads) == 2
    assert payloads[0] == payloads[1]
    assert payloads[0]['payment_id'] == str(payment_id)
    gateway_sleep.assert_awaited_once()


async def test_consumer__unknown_payment__rejects_without_ack(
    *, mocker: MockerFixture, sessions: async_sessionmaker[AsyncSession]
) -> None:
    # arrange
    """Проверяет возврат сообщения в очередь при неизвестном идентификаторе платежа."""
    message = mocker.Mock(spec=RabbitMessage)
    message.body = json.dumps({'payment_id': str(uuid4())}).encode()

    # act
    await handle_payment(message)

    # assert
    message.ack.assert_not_awaited()
    message.reject.assert_awaited_once_with(requeue=True)
