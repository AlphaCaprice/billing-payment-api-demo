from asyncio import sleep
from hashlib import sha256
from random import uniform
from typing import Literal
from uuid import UUID


type PaymentStatus = Literal['succeeded', 'failed']


async def call_payment_gateway(payment_id: UUID) -> PaymentStatus:
    """Имитирует задержку шлюза и возвращает стабильный исход для UUID платежа"""
    await sleep(uniform(2, 5))
    bucket = int.from_bytes(sha256(payment_id.bytes).digest()) % 100
    return 'succeeded' if bucket < 90 else 'failed'
