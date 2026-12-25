"""Database engine, session factory, and initialization helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from vyronix.config import VyronixSettings
from vyronix.db.models import Base, UserProfile


def _configure_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
    """Enable SQLite foreign keys and WAL mode for reliable concurrent access."""
    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.close()


class DatabaseManager:
    """Manages SQLAlchemy 2.0 async engine lifecycle and session creation."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._engine: AsyncEngine = create_async_engine(
            database_url,
            echo=False,
            future=True,
        )
        if database_url.startswith("sqlite"):
            event.listen(self._engine.sync_engine, "connect", _configure_sqlite_pragmas)
        self._session_factory = async_sessionmaker(
            bind=self._engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    @classmethod
    def from_settings(cls, settings: VyronixSettings) -> DatabaseManager:
        settings.ensure_directories()
        return cls(settings.async_database_url)

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    @property
    def sync_engine(self) -> Engine:
        return self._engine.sync_engine

    async def create_schema(self) -> None:
        """Create tables if not already migrated and seed default owner row."""
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await self.ensure_default_profile()

    async def ensure_default_profile(self) -> UserProfile:
        """Ensure a neutral default profile exists without personal PII."""
        async with self.session() as session:
            result = await session.execute(select(UserProfile).limit(1))
            profile = result.scalar_one_or_none()
            if profile is None:
                profile = UserProfile(id=1, full_name="Authorized User")
                session.add(profile)
                await session.commit()
                await session.refresh(profile)
            return profile

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Yield an async database session with clean rollback on errors."""
        async with self._session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    async def dispose(self) -> None:
        """Close underlying connection pools."""
        await self._engine.dispose()
