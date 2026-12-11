from asyncio import timeout
from datetime import UTC, datetime
from uuid import UUID

import aiohttp


WEBHOOK_TIMEOUT: float = 5.0


async def send_webhook(*, url: str, payment_id: UUID, status: str, processed_at: datetime) -> None:
    """Отправляет webhook с общим таймаутом и принимает только ответы 2xx."""
    payload = {
        'payment_id': str(payment_id),
        'status': status,
        'processed_at': processed_at.astimezone(UTC).isoformat(),
    }
    async with (
        timeout(WEBHOOK_TIMEOUT),
        aiohttp.ClientSession(trust_env=True) as client,
        client.post(url, json=payload, allow_redirects=False) as response,
    ):
        await response.read()
        # raise_for_status() пропускает 3xx, а редиректы отключены, поэтому проверяем диапазон явно.
        if not 200 <= response.status < 300:
            raise aiohttp.ClientResponseError(
                response.request_info,
                response.history,
                status=response.status,
                message=response.reason or '',
                headers=response.headers,
            )
