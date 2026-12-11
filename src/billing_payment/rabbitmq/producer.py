from uuid import UUID

from faststream.rabbit import RabbitBroker

from billing_payment.rabbitmq import PAYMENTS_QUEUE, PUBLISH_TIMEOUT


async def send_payment(*, payment_id: UUID, broker: RabbitBroker, queue_name: str = PAYMENTS_QUEUE) -> None:
    await broker.publish(
        {'payment_id': str(payment_id)},
        queue=queue_name,
        mandatory=True,
        persist=True,
        timeout=PUBLISH_TIMEOUT,
    )
