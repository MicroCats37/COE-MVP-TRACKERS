"""The evolution of the schema of the context.

`create_all` creates the tables that do not exist and never alters the ones
that do. A column that a table gained after it was created is added by the
evolution step of the service, and the step has to be **idempotent**: it
does nothing when the column is already there, and it never touches the
data.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import inspect, text

from app.adapters.database import Database

# The shape of the table of the alerts before it gained the incident.
OLD_ALERTS = """
CREATE TABLE alerts (
    id INTEGER NOT NULL PRIMARY KEY,
    tracker_id INTEGER,
    dev_eui VARCHAR(32) NOT NULL,
    event_type VARCHAR(80) NOT NULL,
    severity VARCHAR(20),
    message TEXT,
    occurred_at DATETIME NOT NULL,
    latitude FLOAT,
    longitude FLOAT,
    geofence_id INTEGER,
    data JSON,
    created_at DATETIME NOT NULL
)
"""

# The shape of the table of the people before it gained the DNI.
OLD_PEOPLE = """
CREATE TABLE people (
    id INTEGER NOT NULL PRIMARY KEY,
    full_name VARCHAR(160) NOT NULL,
    email VARCHAR(160),
    phone VARCHAR(40) UNIQUE,
    quebrada VARCHAR(120),
    margin VARCHAR(40),
    geofence_id INTEGER,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
)
"""


async def _columns(database: Database, table: str) -> set[str]:
    """The names of the columns of a table."""
    async with database.engine.begin() as connection:
        return await connection.run_sync(_columns_of, table)


def _columns_of(connection: object, table: str) -> set[str]:
    """The names of the columns of a table, over a synchronous connection."""
    inspector = inspect(connection)
    return {item["name"] for item in inspector.get_columns(table)}


@pytest.fixture
async def old_database(tmp_path: Path) -> Database:
    """A database whose table of the alerts is of an older version."""
    database = Database.for_path(tmp_path / "old.sqlite3")
    async with database.engine.begin() as connection:
        await connection.execute(text(OLD_ALERTS))
    yield database
    await database.dispose()


@pytest.fixture
async def old_people_database(tmp_path: Path) -> Database:
    """A database whose table of the people is of an older version."""
    database = Database.for_path(tmp_path / "old-people.sqlite3")
    async with database.engine.begin() as connection:
        await connection.execute(text(OLD_PEOPLE))
    yield database
    await database.dispose()


async def test_the_schema_adds_the_column_that_the_alerts_gained(
    old_database: Database,
) -> None:
    """A database of an older version gets the column that it lacks."""
    assert "incident_id" not in await _columns(old_database, "alerts")

    await old_database.create_schema()

    assert "incident_id" in await _columns(old_database, "alerts")


async def test_the_schema_does_nothing_when_the_column_is_there(
    database: Database,
) -> None:
    """The step is idempotent: a database of the current version is untouched."""
    before = await _columns(database, "alerts")

    await database.create_schema()

    assert await _columns(database, "alerts") == before


async def test_the_schema_keeps_the_data_of_the_alerts(
    old_database: Database,
) -> None:
    """The evolution adds a column and never touches the rows."""
    async with old_database.session() as session:
        await session.execute(
            text(
                "INSERT INTO alerts (dev_eui, event_type, occurred_at, created_at) "
                "VALUES ('AABBCCDDEEFF0011', 'sos', '2026-11-27T10:12:00Z', "
                "'2026-11-27T10:12:00Z')"
            )
        )
        await session.commit()

    await old_database.create_schema()

    async with old_database.session() as session:
        rows = (await session.execute(text("SELECT dev_eui FROM alerts"))).all()

    assert len(rows) == 1
    assert rows[0][0] == "AABBCCDDEEFF0011"


async def test_the_schema_adds_a_document_column_without_an_index(
    database: Database,
) -> None:
    """A column of a document is added, and it gets no index.

    PostgreSQL cannot index a `json` column with a btree, and the service
    never looks one up: the evolution adds the column and stops there.
    """
    await database.create_schema()

    async with database.session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT name FROM pragma_table_info('incidents') "
                    "WHERE name = 'last_known_position'"
                )
            )
        ).first()

    assert row is not None


async def test_the_schema_adds_the_dni_to_the_people(old_people_database: Database) -> None:
    """A database of an older version gets the DNI that it lacks."""
    assert "dni" not in await _columns(old_people_database, "people")

    await old_people_database.create_schema()

    assert "dni" in await _columns(old_people_database, "people")


async def test_the_schema_fills_the_dni_of_the_people_that_are_there(
    old_people_database: Database,
) -> None:
    """The people that are there keep their data and get a DNI to hold."""
    async with old_people_database.session() as session:
        await session.execute(
            text(
                "INSERT INTO people (full_name, phone, created_at, updated_at) "
                "VALUES ('A person of the COE', '959133726', '2026-12-13T10:00:00Z', "
                "'2026-12-13T10:00:00Z')"
            )
        )
        await session.commit()

    await old_people_database.create_schema()

    async with old_people_database.session() as session:
        rows = (await session.execute(text("SELECT full_name, phone, dni FROM people"))).all()

    assert len(rows) == 1
    assert rows[0][0] == "A person of the COE"
    assert rows[0][1] == "959133726"
    assert rows[0][2] == "PENDING-1"


async def test_the_schema_does_nothing_when_the_dni_is_there(
    old_people_database: Database,
) -> None:
    """The step is idempotent: the DNI of the people is written only once."""
    await old_people_database.create_schema()

    async with old_people_database.session() as session:
        await session.execute(
            text(
                "INSERT INTO people (full_name, dni, created_at, updated_at) "
                "VALUES ('A person of the COE', '07655877', '2026-12-13T10:00:00Z', "
                "'2026-12-13T10:00:00Z')"
            )
        )
        await session.commit()

    await old_people_database.create_schema()

    async with old_people_database.session() as session:
        rows = (await session.execute(text("SELECT dni FROM people"))).all()

    assert [row[0] for row in rows] == ["07655877"]
