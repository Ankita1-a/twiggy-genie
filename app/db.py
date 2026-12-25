from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

# Neon's pooled endpoint runs PgBouncer in transaction mode, where server-side
# prepared statements made on one connection may be missing on the next.
CONNECT_ARGS = {"prepare_threshold": None}


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(
        get_settings().sqlalchemy_url,
        connect_args=CONNECT_ARGS,
        pool_size=5,
        max_overflow=5,
        pool_pre_ping=True,  # Neon closes connections when it scales to zero
        pool_recycle=240,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session
