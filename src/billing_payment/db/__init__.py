import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


sessions: async_sessionmaker[AsyncSession] = async_sessionmaker(expire_on_commit=False)


@asynccontextmanager
async def database_lifespan(_app: FastAPI | None = None) -> AsyncIterator[None]:
    """Управляет пулом PostgreSQL на время жизни процесса."""
    engine = create_async_engine(os.environ['DATABASE_URL'])
    sessions.configure(bind=engine)
    try:
        yield
    finally:
        sessions.configure(bind=None)
        await engine.dispose()
