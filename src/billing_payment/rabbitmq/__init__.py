from faststream.rabbit import Channel, RabbitBroker


PAYMENTS_QUEUE: str = 'payments.new'
PAYMENTS_DLQ: str = 'payments.dlq'
PUBLISH_TIMEOUT: float = 5.0


def create_broker(url: str) -> RabbitBroker:
    return RabbitBroker(
        url,
        timeout=PUBLISH_TIMEOUT,
        default_channel=Channel(publisher_confirms=True, on_return_raises=True),
    )
