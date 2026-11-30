"""The fixtures of the tests of the service."""

from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database import Database, sqlite_url
from app.config import Settings, get_settings, load_settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# A configuration that is known to be valid. The values are placeholders of a
# test: they never reach a deployment.
VALID_ENVIRONMENT = {
    "INFLUX_URL": "http://localhost:8086",
    "INFLUX_TOKEN": "a-token-of-a-test",
    "INFLUX_ORG": "an-organization-of-a-test",
    "INFLUX_BUCKET": "a-bucket-of-a-test",
    "ENVIRONMENT": "development",
    "APP_NAME": "temporary-coe-api",
    # The database of the context of the tests is a SQLite file outside of the
    # repository: a test that opens the database of the deployment would
    # leave a file behind in the working tree. The deployment of Docker reads
    # from PostgreSQL and the URL of the tests says nothing about it.
    "DATABASE_URL": sqlite_url(
        Path(tempfile.gettempdir()) / "temporary-coe-api-tests" / "coe.sqlite3"
    ),
}


@pytest.fixture(autouse=True)
def clean_settings_cache() -> Iterator[None]:
    """The configuration of the process does not leak from one test to another."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Removes the configuration of the deployment from the environment."""
    for name in VALID_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.fixture
def valid_environment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Puts a known configuration in the environment."""
    for name, value in VALID_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


@pytest.fixture
def without_a_file(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Points the configuration at a file that does not exist.

    The file of the machine that runs the test never reaches the settings:
    the suite describes a configuration and not the machine that hosts it.
    """
    monkeypatch.setenv("COE_ENV_FILE", str(PROJECT_ROOT / ".env.absent"))
    return monkeypatch


@pytest.fixture
def settings(valid_environment: pytest.MonkeyPatch, without_a_file: pytest.MonkeyPatch) -> Settings:
    """A configuration that is known to be valid.

    The file is not read: the environment alone describes the configuration,
    so the test does not depend on the file of the machine that runs it.
    """
    return load_settings(env_file=None)


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    """A database of the COE with its schema, in a file of the test.

    The database is a file and not a database in memory: the suite exercises
    the same engine the deployment uses, and a file in a directory of the
    test is thrown away with it.
    """
    database = Database.for_path(tmp_path / "coe.sqlite3")
    await database.create_schema()
    yield database
    await database.dispose()


@pytest.fixture
async def session(database: Database) -> AsyncIterator[AsyncSession]:
    """A session on the database of the test."""
    async with database.session() as session:
        yield session
