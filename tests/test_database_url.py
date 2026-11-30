"""The wiring of the URL of the database.

The deployment reads from PostgreSQL and the URL of the database is the only
thing that says which database it is. These tests prove that the URL is read
with the scheme that the engine needs, that a URL that names a driver the
service does not use is refused before the process starts, and that the
password of the database never shows itself.
"""

from __future__ import annotations

import pytest

from app.adapters.database import Database, database_url, describe_url
from app.config import SettingsError, load_settings

A_POSTGRES_URL = "postgresql+asyncpg://a-user:a-password@postgres:5432/a-database"


def test_the_scheme_of_postgres_names_the_asynchronous_driver() -> None:
    """`postgresql://` and `postgres://` open the connection with asyncpg."""
    assert database_url("postgresql://a-user:a-password@postgres:5432/a-database") == A_POSTGRES_URL
    assert database_url("postgres://a-user:a-password@postgres:5432/a-database") == A_POSTGRES_URL


def test_the_scheme_that_names_the_driver_is_kept() -> None:
    """A URL that already names the driver is left as it is."""
    assert database_url(A_POSTGRES_URL) == A_POSTGRES_URL


def test_the_scheme_of_sqlite_names_its_driver() -> None:
    """`sqlite://` opens the connection with aiosqlite."""
    assert database_url("sqlite:///data/coe.sqlite3") == "sqlite+aiosqlite:///data/coe.sqlite3"
    assert (
        database_url("sqlite+aiosqlite:///data/coe.sqlite3")
        == "sqlite+aiosqlite:///data/coe.sqlite3"
    )


def test_a_url_with_another_driver_is_refused() -> None:
    """A driver that the service does not use never reaches the engine."""
    with pytest.raises(ValueError) as failure:
        database_url("mysql+aiomysql://a-user:a-password@mysql:3306/a-database")

    assert "postgresql+asyncpg" in str(failure.value)


def test_a_url_without_a_scheme_is_refused() -> None:
    """A URL that names no driver is refused."""
    with pytest.raises(ValueError):
        database_url("postgres:5432/a-database")


def test_the_description_of_a_url_hides_its_password() -> None:
    """The report of the seed says where it reads from and not the secret."""
    described = describe_url(A_POSTGRES_URL)

    assert "a-password" not in described
    assert "a-user" in described
    assert "postgres:5432" in described


def test_the_engine_of_postgres_uses_the_asyncpg_dialect() -> None:
    """The engine of a PostgreSQL URL is an engine of asyncpg."""
    database = Database(A_POSTGRES_URL)

    assert database.engine.dialect.name == "postgresql"
    assert database.engine.dialect.driver == "asyncpg"
    assert database.url == A_POSTGRES_URL


def test_the_engine_of_sqlite_uses_the_aiosqlite_dialect() -> None:
    """The engine of a SQLite URL is an engine of aiosqlite."""
    database = Database("sqlite+aiosqlite:///data/coe.sqlite3")

    assert database.engine.dialect.name == "sqlite"
    assert database.engine.dialect.driver == "aiosqlite"


def test_the_configuration_normalizes_the_url_of_the_database(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The configuration reads the URL with the scheme that the engine needs."""
    valid_environment.setenv(
        "DATABASE_URL", "postgresql://a-user:a-password@postgres:5432/a-database"
    )

    configuration = load_settings(env_file=None)

    assert configuration.database_url.get_secret_value() == A_POSTGRES_URL


def test_the_password_of_the_database_is_a_secret(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The URL of the database never shows itself in a representation."""
    valid_environment.setenv("DATABASE_URL", A_POSTGRES_URL)

    configuration = load_settings(env_file=None)

    assert "a-password" not in repr(configuration)
    assert configuration.database_url.get_secret_value() == A_POSTGRES_URL


def test_a_url_of_the_database_that_is_not_a_url_is_refused() -> None:
    """A configuration that names no database stops the process."""
    with pytest.raises(SettingsError) as failure:
        load_settings(env_file=None, DATABASE_URL="not-a-url")

    message = str(failure.value)
    assert "DATABASE_URL" in message
    assert "postgresql+asyncpg" in message
