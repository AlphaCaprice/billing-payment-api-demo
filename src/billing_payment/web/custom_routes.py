import json
from collections.abc import Callable, Coroutine
from decimal import Decimal
from typing import Any, Never

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute


def bounded_decimal(value: str) -> Decimal:
    _, _, exponent = value.lower().partition('e')
    if len(value) > 40 or (exponent and abs(int(exponent)) > 250):
        raise HTTPException(status_code=422, detail='Decimal number is outside the supported format')
    return Decimal(value)


def reject_constant(value: str) -> Never:
    raise HTTPException(status_code=422, detail=f'{value} is not a valid JSON number')


class DecimalRequest(Request):
    async def json(self) -> Any:
        if not hasattr(self, '_json'):
            self._json = json.loads(await self.body(), parse_float=bounded_decimal, parse_constant=reject_constant)
        return self._json


class DecimalRoute(APIRoute):
    """Кастомный route, корректно обрабатывающий пришедшие float значения с большим количеством знаков после запятой"""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def handle_request(request: Request) -> Response:
            return await handle(DecimalRequest(request.scope, request.receive))

        return handle_request
