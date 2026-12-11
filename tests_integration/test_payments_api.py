import asyncio
import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


BODY = {'amount': '12.50', 'currency': 'RUB', 'description': '', 'webhook_url': 'https://example.org/hook'}
PATH = '/api/v1/payments'
HEADERS = {'X-API-Key': 'test', 'Idempotency-Key': 'one'}


@pytest.mark.asyncio
async def test_create_payment__valid_request__saves_payment_and_outbox(
    *, client: TestClient, engine: AsyncEngine
) -> None:
    """Проверяет, что API сохраняет платёж и связанное событие outbox."""
    # act
    response = await asyncio.to_thread(client.post, PATH, json=BODY, headers=HEADERS)
    assert response.status_code == 200
    created = response.json()
    payment_id = UUID(created['payment_id'])
    detail = await asyncio.to_thread(client.get, f'{PATH}/{payment_id}', headers=HEADERS)

    # assert
    assert payment_id.version == 4
    assert detail.status_code == 200
    assert detail.json() == {
        **BODY,
        **created,
        'status': 'pending',
        'idempotency_key': 'one',
        'metadata': {},
        'processed_at': None,
        'webhook_delivered_at': None,
    }
    async with engine.connect() as conn:
        assert await conn.scalar(text('SELECT payment_id FROM payment_outbox')) == payment_id


@pytest.mark.asyncio
async def test_create_payment__repeated_idempotency_key__rejects_duplicate(
    *, client: TestClient, engine: AsyncEngine
) -> None:
    """Проверяет, что повторный запрос с тем же ключом не создаёт платёж и событие outbox."""
    # act
    accepted = await asyncio.to_thread(client.post, PATH, json=BODY, headers=HEADERS)
    duplicate = await asyncio.to_thread(client.post, PATH, json=BODY, headers=HEADERS)

    # assert
    assert accepted.status_code == 200
    assert duplicate.status_code == 400
    assert duplicate.json()['detail'] == 'Платёж с таким Idempotency-Key уже создан'
    async with engine.connect() as conn:
        assert await conn.scalar(text('SELECT count(*) FROM payments')) == 1
        assert await conn.scalar(text('SELECT count(*) FROM payment_outbox')) == 1


@pytest.mark.parametrize(
    ('field', 'value'),
    [('currency', 'GBP'), ('metadata', None)],
)
def test_create_payment__invalid_field__returns_422(*, client: TestClient, field: str, value: object) -> None:
    # arrange: общие входные данные и фикстуры
    # act & assert
    """Проверяет ответ 422 при неподдерживаемой валюте или некорректных метаданных."""
    assert (client.post(PATH, json={**BODY, field: value}, headers=HEADERS)).status_code == 422


def test_create_payment__number_and_nested_metadata__round_trip(client: TestClient) -> None:
    # arrange
    """Проверяет сохранение числовой суммы и вложенных метаданных при создании и чтении платежа."""
    body = {**BODY, 'amount': 12.5, 'metadata': {'items': [1, 2.5, None]}}
    # act
    response = client.post(PATH, json=body, headers=HEADERS)
    detail = client.get(f'{PATH}/{response.json()["payment_id"]}', headers=HEADERS)
    # assert
    assert detail.json()['amount'] == '12.50'
    assert detail.json()['metadata'] == body['metadata']


def test_payments__invalid_access_and_identifiers__expected_status(client: TestClient) -> None:
    # arrange: общие входные данные и фикстуры
    # act & assert
    """Проверяет коды ответов при ошибках авторизации, валидации и отсутствии платежа."""
    assert (client.post(PATH, json=BODY)).status_code == 401
    assert (client.get(f'{PATH}/{uuid4()}', headers={'X-API-Key': 'bad'})).status_code == 401
    assert (client.post(PATH, json=BODY, headers={'X-API-Key': 'test'})).status_code == 422
    assert (client.get(f'{PATH}/bad', headers=HEADERS)).status_code == 422
    assert (client.get(f'{PATH}/{uuid4()}', headers=HEADERS)).status_code == 404


def test_create_payment__precise_json_number__preserves_cents(client: TestClient) -> None:
    # arrange
    """Проверяет сохранение копеек для максимальной суммы, переданной числом в JSON."""
    raw = json.dumps(BODY).replace('"12.50"', '9999999999.99')
    # act
    response = client.post(PATH, content=raw, headers={**HEADERS, 'Content-Type': 'application/json'})
    detail = client.get(f'{PATH}/{response.json()["payment_id"]}', headers=HEADERS)
    # assert
    assert detail.json()['amount'] == '9999999999.99'


@pytest.mark.parametrize('number', ['1.2300000000000000001', '1e999999', 'NaN'])
def test_create_payment__invalid_raw_json_number__returns_422(*, client: TestClient, number: str) -> None:
    # arrange
    """Проверяет ответ 422 для недопустимой точности и специальных числовых значений в JSON."""
    raw = json.dumps(BODY).replace('"12.50"', number)
    # act
    response = client.post(PATH, content=raw, headers={**HEADERS, 'Content-Type': 'application/json'})
    # assert
    assert response.status_code == 422
