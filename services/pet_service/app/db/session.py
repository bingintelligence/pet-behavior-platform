from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TypeAlias

from fastapi import Request
from sqlalchemy.exc import (
    DBAPIError,
    SQLAlchemyError,
)
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.exceptions import DatabaseUnavailableError
from app.core.settings import Settings, get_settings


logger = logging.getLogger(__name__)


AsyncSessionFactory: TypeAlias = async_sessionmaker[AsyncSession]


def create_database_engine(
    settings: Settings,
) -> AsyncEngine:
    """
    Create the process-level asynchronous SQLAlchemy engine.

    The engine owns the database connection pool and should be created once
    during application startup, then disposed during application shutdown.
    """

    return create_async_engine(
        settings.database_url,
        echo=settings.database_echo,
        pool_pre_ping=settings.database_pool_pre_ping,
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        pool_timeout=settings.database_pool_timeout_seconds,
        pool_recycle=settings.database_pool_recycle_seconds,
        connect_args={
            "server_settings": {
                "application_name": settings.service_name,
            },
            "command_timeout": (
                settings.database_command_timeout_seconds
            ),
        },
    )


def create_session_factory(
    engine: AsyncEngine,
) -> AsyncSessionFactory:
    """
    Create an asynchronous SQLAlchemy session factory.

    ``expire_on_commit=False`` prevents ORM attributes from expiring
    immediately after commit, which avoids implicit database access when
    response schemas are built from committed objects.
    """

    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        autoflush=False,
        expire_on_commit=False,
    )


def get_session_factory_from_request(
    request: Request,
) -> AsyncSessionFactory:
    """
    Return the session factory initialized by the lifespan manager.
    """

    session_factory: AsyncSessionFactory | None = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if session_factory is None:
        raise RuntimeError(
            "Database session factory has not been initialized."
        )

    return session_factory


async def get_db_session(
    request: Request,
) -> AsyncIterator[AsyncSession]:
    """
    Provide one SQLAlchemy session for one FastAPI request.

    This dependency intentionally does not commit automatically. The service
    layer owns transaction boundaries and must call ``commit()`` explicitly.

    If an exception leaves an open transaction, the dependency rolls it back
    before closing the session.
    """

    session_factory = get_session_factory_from_request(
        request
    )

    async with session_factory() as session:
        try:
            yield session

        except DBAPIError as exc:
            if session.in_transaction():
                await session.rollback()

            logger.exception(
                "Database operation failed.",
                extra={
                    "connection_invalidated": (
                        exc.connection_invalidated
                    ),
                },
            )

            if exc.connection_invalidated:
                raise DatabaseUnavailableError() from exc

            raise

        except SQLAlchemyError:
            if session.in_transaction():
                await session.rollback()

            logger.exception(
                "SQLAlchemy operation failed."
            )

            raise

        except Exception:
            if session.in_transaction():
                await session.rollback()

            raise


@asynccontextmanager
async def session_scope(
    session_factory: AsyncSessionFactory,
) -> AsyncIterator[AsyncSession]:
    """
    Provide a transaction-owning session outside FastAPI dependencies.

    Intended for background jobs, event consumers, migration utilities,
    startup tasks, and command-line scripts.

    The context manager commits on success and rolls back on failure.
    """

    async with session_factory() as session:
        try:
            yield session
            await session.commit()

        except DBAPIError as exc:
            if session.in_transaction():
                await session.rollback()

            logger.exception(
                "Transactional database operation failed.",
                extra={
                    "connection_invalidated": (
                        exc.connection_invalidated
                    ),
                },
            )

            if exc.connection_invalidated:
                raise DatabaseUnavailableError() from exc

            raise

        except Exception:
            if session.in_transaction():
                await session.rollback()

            raise


async def dispose_database_engine(
    engine: AsyncEngine,
) -> None:
    """
    Dispose the engine and close all pooled database connections.
    """

    await engine.dispose()


def create_standalone_session_factory(
    settings: Settings | None = None,
) -> tuple[
    AsyncEngine,
    AsyncSessionFactory,
]:
    """
    Create an engine and session factory outside the FastAPI lifecycle.

    The caller owns the returned engine and must eventually call:

        await dispose_database_engine(engine)

    This helper is suitable for workers, scripts, and test fixtures.
    """

    resolved_settings = settings or get_settings()

    engine = create_database_engine(
        resolved_settings
    )

    session_factory = create_session_factory(
        engine
    )

    return engine, session_factory
