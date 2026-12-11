import asyncio
import logging
import os
from uuid import UUID

from faststream import AckPolicy, FastStream
from faststream.rabbit import Channel, RabbitBroker, RabbitQueue
from faststream.rabbit.annotations import RabbitMessage
from pydantic import BaseModel

from billing_payment.db import database_lifespan
from billing_payment.rabbitmq import PAYMENTS_QUEUE, create_broker
from billing_payment.services.payment_processing import process_payment


logger: logging.Logger = logging.getLogger(__name__)


class PaymentEvent(BaseModel):
    payment_id: UUID


async def handle_payment(message: RabbitMessage) -> None:
    """Обрабатывает сообщение очереди с ручным подтверждением при успехе
    или реджектом и возвратом в очередь в случае ошибки"""
    try:
        event = PaymentEvent.model_validate_json(message.body)
        await process_payment(event.payment_id)
    except Exception:
        logger.exception('Could not process payment event')
        await message.reject(requeue=True)
    else:
        await message.ack()


def make_consumer(broker: RabbitBroker, *, queue_name: str = PAYMENTS_QUEUE) -> FastStream:
    subscriber = broker.subscriber(
        RabbitQueue(queue_name, declare=False),
        channel=Channel(prefetch_count=1),
        ack_policy=AckPolicy.MANUAL,
    )
    subscriber(handle_payment)
    return FastStream(broker, lifespan=database_lifespan)


async def main() -> None:
    broker = create_broker(os.environ['RABBITMQ_URL'])
    await make_consumer(broker).run()


if __name__ == '__main__':
    asyncio.run(main())
