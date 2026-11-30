"""The connection to the database of the context of the COE.

The database of the deployment is **PostgreSQL**, and the service opens it
through an **asynchronous** engine with the driver `asyncpg`: the routes and
the WebSocket channel of the service are asynchronous and a blocking read of
a database in the middle of an event loop is a read that stops every other
request.

The engine is built from a **URL** and the URL is the only thing that says
which database it is. The URL of the deployment is
`postgresql+asyncpg://user:password@host:5432/database`; the URL of a
developer that runs the service alone is `sqlite+aiosqlite:///data/coe.sqlite3`
and it is what the tests of the suite use.

The dialect decides the few things that are not the same in the two
databases: the arguments of the connection, the pragma of the foreign keys
and the shape of the instants. Everything else — the tables, the
repositories and the seed — is the same code for the two.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.adapters.database.models import Base

__all__ = [
    "Database",
    "database_url",
    "describe_url",
    "is_postgres",
    "is_sqlite",
    "sqlite_url",
]

# The schemes the service opens. `postgresql` and `postgres` are the schemes
# that people write; `postgresql+asyncpg` is the scheme that names the
# driver that the service uses.
_POSTGRES_SCHEMES = ("postgresql+asyncpg", "postgresql", "postgres")
_SQLITE_SCHEMES = ("sqlite+aiosqlite", "sqlite")

# The scheme that the engine of PostgreSQL is built with.
_ASYNC_PG_SCHEME = "postgresql+asyncpg"
# The scheme that the engine of SQLite is built with.
_ASYNC_SQLITE_SCHEME = "sqlite+aiosqlite"


def database_url(url: str) -> str:
    """The URL of the database, with the scheme that the engine needs.

    The service is asynchronous and every driver of it is asynchronous too,
    so the scheme of the URL says which driver opens the connection:
    `postgresql` and `postgres` become `postgresql+asyncpg`, and `sqlite`
    becomes `sqlite+aiosqlite`. A URL that already carries the driver is
    left as it is.

    A URL with another scheme is refused: a driver that the service does not
    use, or a driver that is not asynchronous, would fail at the first query
    instead of at the start of the process.
    """
    candidate = url.strip()
    if not candidate:
        raise ValueError("the URL of the database is empty")

    scheme, separator, remainder = candidate.partition("://")
    if not separator:
        raise ValueError(
            "the URL of the database must carry a scheme: "
            "postgresql+asyncpg:// or sqlite+aiosqlite://"
        )

    normalized = scheme.lower()
    if normalized in ("postgresql", "postgres"):
        return f"{_ASYNC_PG_SCHEME}://{remainder}"
    if normalized == "sqlite":
        return f"{_ASYNC_SQLITE_SCHEME}://{remainder}"
    if normalized in (_ASYNC_PG_SCHEME, _ASYNC_SQLITE_SCHEME):
        return f"{normalized}://{remainder}"
    raise ValueError(
        "the URL of the database must be postgresql+asyncpg:// or sqlite+aiosqlite://, "
        f"and not {scheme}://"
    )


def sqlite_url(path: Path) -> str:
    """The URL of the database of a file.

    The path is written with forward slashes so the URL is the same on every
    operating system, and an absolute one is kept absolute: a relative path
    would point at a different file depending on the directory the process
    was started from.
    """
    absolute = path if path.is_absolute() else (Path.cwd() / path)
    return f"{_ASYNC_SQLITE_SCHEME}:///{absolute.as_posix()}"


def is_postgres(url: str) -> bool:
    """Whether the URL names a PostgreSQL database."""
    return make_url(url).get_backend_name() == "postgresql"


def is_sqlite(url: str) -> bool:
    """Whether the URL names a SQLite database."""
    return make_url(url).get_backend_name() == "sqlite"


def describe_url(url: str) -> str:
    """The URL of the database with its password hidden.

    The URL of a deployment carries the password of the database. The report
    of the seed and the log of the process show where the service reads from
    and never the secret that lets it in.
    """
    parsed = make_url(url)
    if parsed.password is None:
        return url
    return parsed.render_as_string(hide_password=True)


class Database:
    """The database of the COE and the sessions that read and write it.

    The object owns the engine, so it owns the pool: whoever builds it is
    the one that closes it.
    """

    def __init__(self, url: str) -> None:
        self._url = database_url(url)
        self._engine: AsyncEngine = create_async_engine(self._url, **_engine_options(self._url))
        self._sessions = async_sessionmaker(
            self._engine,
            expire_on_commit=False,
        )
        if is_sqlite(self._url):
            _enable_foreign_keys(self._engine)

    @classmethod
    def for_path(cls, path: Path) -> Database:
        """The database of a file, with its directory ready to receive it.

        The file is SQLite and it is what the tests of the suite use: the
        deployment reads from PostgreSQL and the file keeps the suite fast
        and free of a server.
        """
        absolute = path if path.is_absolute() else (Path.cwd() / path)
        absolute.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite_url(absolute))

    @property
    def url(self) -> str:
        """The URL of the database, as the engine reads it."""
        return self._url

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


def _engine_options(url: str) -> dict[str, object]:
    """The arguments of the engine that the dialect of the URL needs.

    SQLite wants its connection to outlive the thread that opened it, and
    PostgreSQL wants to know whether the connection of the pool is still
    alive: a database that was restarted answers a ping and the pool opens
    a new connection instead of failing the request.
    """
    if is_sqlite(url):
        return {"connect_args": {"check_same_thread": False}}
    return {"pool_pre_ping": True}


def _enable_foreign_keys(engine: AsyncEngine) -> None:
    """Makes SQLite enforce the foreign keys.

    SQLite ignores them by default, and a database that ignores them holds
    assignments of trackers that do not exist. The pragma is set on every
    connection of the pool, because the pragma belongs to the connection and
    not to the file.

    PostgreSQL enforces them on its own and it does not know the pragma.
    """

    @event.listens_for(engine.sync_engine, "connect")
    def _set_the_pragma(dbapi_connection: object, connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()
