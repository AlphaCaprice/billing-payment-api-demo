from asyncio import CancelledError
from collections.abc import Awaitable, Callable
from uuid import UUID, uuid4

import pytest
from faststream.rabbit import RabbitBroker
from pytest_mock import MockerFixture
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from billing_payment.services import payment_outbox as publisher


pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize(('result', 'pauses'), [(True, 0), (False, 1), (SQLAlchemyError(), 1)])
async def test_publish_forever__poll_result__pauses_only_when_no_progress(
    *, mocker: MockerFixture, result: bool | SQLAlchemyError, pauses: int
) -> None:
    """Проверяет паузу при пустом outbox или ошибке и немедленный опрос после публикации."""
    # arrange
    session = mocker.MagicMock(spec=AsyncSession)
    session.__aenter__.return_value = session
    session_factory = mocker.Mock(spec=async_sessionmaker, return_value=session)
    send = mocker.AsyncMock()
    publish = mocker.patch.object(publisher, 'publish_one', side_effect=[result, CancelledError])
    sleep = mocker.patch.object(publisher, 'sleep')

    # act
    with pytest.raises(CancelledError):
        await publisher.publish_forever(session_factory=session_factory, send=send)

    # assert
    assert publish.await_args_list == [mocker.call(session=session, send=send, now=mocker.ANY)] * 2
    assert sleep.await_args_list == [mocker.call(publisher.POLL_INTERVAL)] * pauses
    assert session.__aexit__.await_count == 2


async def test_main__configured_publisher__publishes_and_closes_resources(*, mocker: MockerFixture) -> None:
    """Проверяет передачу подключения и функции публикации в цикл outbox и закрытие ресурсов."""
    # arrange
    payment_id = uuid4()
    database_url = 'postgresql+asyncpg://test'
    rabbitmq_url = 'amqp://guest:guest@localhost/'
    mocker.patch.dict(publisher.os.environ, {'DATABASE_URL': database_url, 'RABBITMQ_URL': rabbitmq_url})
    engine = mocker.Mock(spec=AsyncEngine)
    broker = mocker.MagicMock(spec=RabbitBroker)
    make_engine = mocker.patch.object(publisher, 'create_async_engine', return_value=engine)
    make_broker = mocker.patch.object(publisher, 'create_broker', return_value=broker)
    send_payment = mocker.patch.object(publisher, 'send_payment')

    async def publish_once(
        *, session_factory: async_sessionmaker[AsyncSession], send: Callable[[UUID], Awaitable[None]]
    ) -> None:
        assert session_factory.kw['bind'] is engine
        await send(payment_id)

    mocker.patch.object(publisher, 'publish_forever', side_effect=publish_once)

    # act
    await publisher.main()

    # assert
    make_engine.assert_called_once_with(database_url)
    make_broker.assert_called_once_with(rabbitmq_url)
    send_payment.assert_awaited_once_with(payment_id=payment_id, broker=broker)
    broker.__aenter__.assert_awaited_once()
    broker.__aexit__.assert_awaited_once()
    engine.dispose.assert_awaited_once()
