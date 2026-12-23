"""Async SQLAlchemy engine and session management for PostgreSQL + pgvector."""

from __future__ import annotations

from collections.abc import AsyncIterator
import logging

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_engine_url: str | None = None


def get_db_engine(settings: Settings | None = None) -> AsyncEngine:
    """Return a cached AsyncEngine configured from Settings."""
    global _engine, _session_factory, _engine_url
    cfg = settings or get_settings()
    if _engine is None or _engine_url != cfg.database_url:
        _engine = create_async_engine(
            cfg.database_url,
            echo=cfg.db_echo,
            pool_size=cfg.db_pool_size,
            max_overflow=cfg.db_max_overflow,
            pool_pre_ping=True,
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        _engine_url = cfg.database_url
    return _engine


def get_session_factory(settings: Settings | None = None) -> async_sessionmaker[AsyncSession]:
    """Return the cached async_sessionmaker bound to the active engine."""
    get_db_engine(settings)
    assert _session_factory is not None
    return _session_factory


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a scoped AsyncSession."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def dispose_db_engine() -> None:
    """Dispose the cached engine cleanly during application shutdown."""
    global _engine, _session_factory, _engine_url
    if _engine is not None:
        await _engine.dispose()
        logger.info("Disposed async PostgreSQL engine.")
    _engine = None
    _session_factory = None
    _engine_url = None
