"""The connection to the SQLite database of the COE.

The database is a file of the deployment. The service opens it through an
**asynchronous** engine, because the routes and the WebSocket channel of the
service are asynchronous and a blocking read of a database in the middle of
an event loop is a read that stops every other request.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.adapters.sqlite.models import Base

__all__ = ["Database", "sqlite_url"]


def sqlite_url(path: Path) -> str:
    """The URL of the database of a file.

    The path is written with forward slashes so the URL is the same on every
    operating system, and an absolute one is kept absolute: a relative path
    would point at a different file depending on the directory the process
    was started from.
    """
    absolute = path if path.is_absolute() else (Path.cwd() / path)
    return f"sqlite+aiosqlite:///{absolute.as_posix()}"


class Database:
    """The database of the COE and the sessions that read and write it.

    The object owns the engine, so it owns the pool: whoever builds it is
    the one that closes it.
    """

    def __init__(self, url: str) -> None:
        self._engine: AsyncEngine = create_async_engine(
            url,
            connect_args={"check_same_thread": False},
        )
        self._sessions = async_sessionmaker(
            self._engine,
            expire_on_commit=False,
        )
        _enable_foreign_keys(self._engine)

    @classmethod
    def for_path(cls, path: Path) -> Database:
        """The database of a file, with its directory ready to receive it."""
        absolute = path if path.is_absolute() else (Path.cwd() / path)
        absolute.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite_url(absolute))

    @property
    def engine(self) -> AsyncEngine:
        """The engine of the database, for the schema and for the diagnostics."""
        return self._engine

    async def create_schema(self) -> None:
        """Creates the tables that do not exist yet.

        The database is disposable and the schema is small, so it is created
        from the models instead of being migrated: a database of an older
        version is thrown away and created again.
        """
        async with self._engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """A session that is closed when the block ends."""
        async with self._sessions() as session:
            yield session

    async def dispose(self) -> None:
        """Closes the pool of connections."""
        await self._engine.dispose()


def _enable_foreign_keys(engine: AsyncEngine) -> None:
    """Makes SQLite enforce the foreign keys.

    SQLite ignores them by default, and a database that ignores them holds
    assignments of trackers that do not exist. The pragma is set on every
    connection of the pool, because the pragma belongs to the connection and
    not to the file.
    """

    @event.listens_for(engine.sync_engine, "connect")
    def _set_the_pragma(dbapi_connection: object, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()
