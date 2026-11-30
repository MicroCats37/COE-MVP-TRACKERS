"""The tables of the context as PostgreSQL reads them.

The deployment reads from PostgreSQL and the tables are written in SQLAlchemy,
so a table that PostgreSQL refuses is a table that the deployment cannot
create. These tests compile the schema with the dialect of the deployment and
they prove the three things that the two databases spell differently:

- the **instants** are stored with a time zone in PostgreSQL;
- the **default of a flag** is `true` in PostgreSQL and `1` in SQLite;
- the **uniqueness of an open assignment** is partial in both of them, which
  means that the history of the closed assignments is kept.
"""

from __future__ import annotations

from sqlalchemy.dialects import sqlite
from sqlalchemy.dialects.postgresql import asyncpg as postgresql_asyncpg
from sqlalchemy.schema import CreateIndex, CreateTable

from app.adapters.database.models import Base

# The dialect of the deployment: the driver is `asyncpg`.
POSTGRES = postgresql_asyncpg.dialect()
# The dialect of the tests of the suite: the driver is `aiosqlite`.
SQLITE = sqlite.dialect()


def _table_ddl(table_name: str, dialect: object) -> str:
    """The `CREATE TABLE` of a table of the context, as the dialect writes it."""
    table = Base.metadata.tables[table_name]
    return str(CreateTable(table).compile(dialect=dialect))


def _index_ddl(index_name: str, dialect: object) -> str:
    """The `CREATE INDEX` of an index of the context, as the dialect writes it."""
    for table in Base.metadata.tables.values():
        for index in table.indexes:
            if index.name == index_name:
                return str(CreateIndex(index).compile(dialect=dialect))
    raise AssertionError(f"The index {index_name} does not exist.")


def test_the_schema_of_the_context_compiles_for_postgresql() -> None:
    """Every table and every index of the context is valid DDL for PostgreSQL."""
    for table in Base.metadata.sorted_tables:
        assert str(CreateTable(table).compile(dialect=POSTGRES))
        for index in table.indexes:
            assert str(CreateIndex(index).compile(dialect=POSTGRES))


def test_the_instants_are_stored_with_a_time_zone_in_postgresql() -> None:
    """An instant of PostgreSQL carries its own offset."""
    ddl = _table_ddl("trackers", POSTGRES)

    assert "TIMESTAMP WITH TIME ZONE" in ddl


def test_the_instants_are_stored_without_a_time_zone_in_sqlite() -> None:
    """SQLite has no time zone of its own and the instant is a naive UTC one."""
    ddl = _table_ddl("trackers", SQLITE)

    assert "TIMESTAMP WITH TIME ZONE" not in ddl
    assert "DATETIME" in ddl


def test_the_flag_of_a_tracker_defaults_to_true_in_postgresql() -> None:
    """The default of a flag is a boolean in PostgreSQL."""
    ddl = _table_ddl("trackers", POSTGRES)

    assert "DEFAULT true" in ddl


def test_the_flag_of_a_tracker_defaults_to_one_in_sqlite() -> None:
    """The default of a flag is the number that SQLite understands."""
    ddl = _table_ddl("trackers", SQLITE)

    assert "DEFAULT 1" in ddl


def test_the_uniqueness_of_an_open_assignment_is_partial_in_postgresql() -> None:
    """A pair of a tracker and a person may be assigned again once it is closed."""
    ddl = _index_ddl("tracker_assignments_open_uq", POSTGRES)

    assert "UNIQUE" in ddl
    assert "WHERE unassigned_at IS NULL" in ddl


def test_the_uniqueness_of_an_open_assignment_is_partial_in_sqlite() -> None:
    """The same rule holds in the database of the tests."""
    ddl = _index_ddl("tracker_assignments_open_uq", SQLITE)

    assert "UNIQUE" in ddl
    assert "WHERE unassigned_at IS NULL" in ddl


def test_the_geometry_of_a_geofence_is_a_json_column_in_postgresql() -> None:
    """The GeoJSON of a fence is stored as a document of the database."""
    ddl = _table_ddl("geofences", POSTGRES)

    assert "JSON" in ddl


def test_the_identity_of_a_receipt_is_unique_in_postgresql() -> None:
    """The receipt of a confirmation is unique by the pair it carries."""
    ddl = _table_ddl("confirmation_receipts", POSTGRES)

    assert "UNIQUE (dev_eui, saved_at)" in ddl
