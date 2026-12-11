import os
from collections.abc import AsyncIterator, Iterator
from functools import partial
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from billing_payment import app, db
from billing_payment.db import Base


@pytest.fixture(scope='session')
def test_database_url() -> str:
    url = os.getenv('TEST_DATABASE_URL', default='')
    return url


@pytest.fixture(scope='session')
def rabbitmq_url() -> str:
    url = os.getenv('TEST_RABBITMQ_URL', default='')
    return url


@pytest_asyncio.fixture
async def database_schema(test_database_url: str) -> AsyncIterator[str]:
    """Создаёт отдельную схему PostgreSQL для теста и удаляет её после завершения."""
    schema = f'test_{uuid4().hex}'
    db = create_async_engine(test_database_url)
    try:
        async with db.begin() as conn:
            await conn.execute(CreateSchema(schema))
        yield schema
    finally:
        async with db.begin() as conn:
            await conn.execute(DropSchema(schema, cascade=True))
        await db.dispose()


@pytest_asyncio.fixture
async def engine(*, test_database_url: str, database_schema: str) -> AsyncIterator[AsyncEngine]:
    """Готовит таблицы в схеме текущего теста и предоставляет подключение для проверок."""
    test_engine = create_async_engine(
        test_database_url, connect_args={'server_settings': {'search_path': database_schema}}
    )
    try:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield test_engine
    finally:
        await test_engine.dispose()


@pytest.fixture
def sessions(*, engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> async_sessionmaker[AsyncSession]:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, 'sessions', factory)
    return factory


@pytest.fixture
def client(*, engine: AsyncEngine, database_schema: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv('DATABASE_URL', engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv('API_KEY', 'test')
    # TestClient запускает lifespan в своём цикле событий и получает отдельный пул.
    monkeypatch.setattr(
        db,
        'create_async_engine',
        partial(create_async_engine, connect_args={'server_settings': {'search_path': database_schema}}),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
