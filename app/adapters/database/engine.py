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

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Connection, make_url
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
        """Creates the tables that do not exist yet and evolves the old ones.

        The database is disposable and the schema is small, so the **tables**
        are created from the models instead of being migrated: a database of
        an older version is thrown away and created again.

        A **column** that a table gained after it was created is another
        matter: `create_all` never alters a table that already exists, so
        the evolution of the schema is written down here and applied by
        hand. The step is idempotent: it does nothing when the column is
        already there, and the database of the tests is always created from
        the models and never needs it.
        """
        async with self._engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            await connection.run_sync(_evolve_schema)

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


# The evolution of the schema: the columns that a table of the deployment
# gained after the table was created. `create_all` creates the tables that
# do not exist and never alters the ones that do, so the columns are added
# here, by hand, one statement each.
#
# Every step is **idempotent**: it is applied only when the column is
# missing, and a database that was created from the models of the current
# version never needs any of them.
#
# The index is written down when the column is **queried** by it. A column
# of a document has no index: PostgreSQL cannot index a `json` column and
# the service never looks one up.
#
# The type of a column is written by a **function of the dialect**: the two
# databases do not spell an instant the same way.
def _datetime_of(dialect: str) -> str:
    """The type of an instant in the dialect of the database."""
    return "TIMESTAMP WITH TIME ZONE" if dialect == "postgresql" else "DATETIME"


@dataclass(frozen=True)
class SchemaEvolution:
    """A column that a table of the deployment gained after it was created.

    The column is added first and it is filled afterwards: a column that is
    required cannot be added to a table that holds rows without giving them
    a value first.
    """

    table: str
    column: str
    declaration: Callable[[str], str]
    index: str | None = None
    unique: bool = False
    backfill: Callable[[str], str] | None = None
    required: bool = False


_SCHEMA_EVOLUTIONS: tuple[SchemaEvolution, ...] = (
    # The incident of an alert. The link replaced the copy of the evidence
    # that the incident used to carry inside itself: the alert points at its
    # incident and the evidence is read from the alerts.
    SchemaEvolution(
        table="alerts",
        column="incident_id",
        declaration=lambda _dialect: "integer REFERENCES incidents(id) ON DELETE SET NULL",
        index="alerts_incident_id_idx",
    ),
    # Where the position of an incident comes from, and the last known one
    # when the report carried no coordinates.
    SchemaEvolution(
        table="incidents",
        column="position_source",
        declaration=lambda _dialect: "character varying(20) NOT NULL DEFAULT 'unknown'",
    ),
    SchemaEvolution(
        table="incidents",
        column="last_known_position",
        declaration=lambda _dialect: "JSON",
    ),
    # The instant in which the operator took the incident.
    SchemaEvolution(
        table="incidents",
        column="handled_at",
        declaration=_datetime_of,
    ),
    # The DNI of a person. The column is **required**, so the rows that the
    # table already holds need a value before the column refuses the empty
    # one: the value is a placeholder that the seed replaces with the DNI of
    # the roster, and it is unique so that the index of the column can be
    # built.
    SchemaEvolution(
        table="people",
        column="dni",
        declaration=lambda _dialect: "character varying(20)",
        index="people_dni_uq",
        unique=True,
        backfill=lambda _dialect: (
            "UPDATE people SET dni = 'PENDING-' || CAST(id AS TEXT) WHERE dni IS NULL"
        ),
        required=True,
    ),
)


def _evolve_schema(connection: Connection) -> None:
    """Adds the columns that the tables of the deployment are missing.

    The step is the **only** migration of the service and it is deliberately
    small: the schema of the context is disposable and a column is all that
    it ever needed.

    The step is idempotent and it never touches the data: it adds what is
    missing and leaves everything else alone. The rows of a column that is
    required are filled with a placeholder, because a column that refuses
    the empty value cannot be added to a table that holds rows.
    """
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    dialect = connection.dialect.name

    for evolution in _SCHEMA_EVOLUTIONS:
        if evolution.table not in tables:
            continue
        columns = {item["name"] for item in inspector.get_columns(evolution.table)}
        if evolution.column in columns:
            continue
        connection.execute(
            text(
                f'ALTER TABLE "{evolution.table}" ADD COLUMN "{evolution.column}" '
                f"{evolution.declaration(dialect)}"
            ),
        )
        if evolution.backfill is not None:
            connection.execute(text(evolution.backfill(dialect)))
        if evolution.required and dialect == "postgresql":
            # PostgreSQL refuses the empty value of a required column and
            # SQLite cannot change the nullability of a column that is
            # already there: the table of SQLite keeps the column optional
            # and the models refuse the empty DNI in every case.
            connection.execute(
                text(
                    f'ALTER TABLE "{evolution.table}" '
                    f'ALTER COLUMN "{evolution.column}" SET NOT NULL'
                ),
            )
        if evolution.index is not None:
            unique = "UNIQUE " if evolution.unique else ""
            connection.execute(
                text(
                    f'CREATE {unique}INDEX "{evolution.index}" '
                    f'ON "{evolution.table}" ("{evolution.column}")'
                ),
            )
