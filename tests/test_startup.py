"""The validation of the configuration at startup.

The service reads its configuration once, when the process starts. This suite
proves that a configuration that is missing stops the process with a message
that names the value, and that a configuration that is complete builds an
application that answers.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import SettingsError, get_settings, load_settings
from app.factory import create_app
from tests.conftest import PROJECT_ROOT, VALID_ENVIRONMENT


def test_the_configuration_fails_clearly_without_the_mandatory_values(
    clean_environment: pytest.MonkeyPatch,
    without_a_file: pytest.MonkeyPatch,
) -> None:
    """A missing value is named, not swallowed."""
    with pytest.raises(SettingsError) as failure:
        load_settings(env_file=None)

    message = str(failure.value)
    assert "INFLUX_URL" in message
    assert "INFLUX_TOKEN" in message
    assert "INFLUX_ORG" in message
    assert "INFLUX_BUCKET" in message
    assert ".env.example" in message


def test_the_configuration_is_read_from_the_environment(
    valid_environment: pytest.MonkeyPatch,
    without_a_file: pytest.MonkeyPatch,
) -> None:
    """The values of the environment reach the configuration."""
    configuration = load_settings(env_file=None)

    assert configuration.influx_url == "http://localhost:8086"
    assert configuration.influx_org == "an-organization-of-a-test"
    assert configuration.influx_bucket == "a-bucket-of-a-test"
    assert configuration.environment == "development"


def test_the_file_of_the_deployment_provides_the_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The `.env` file of the deployment is read when it exists."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "INFLUX_URL=http://influx:8086\nINFLUX_TOKEN=a-token-of-a-file\n"
        "INFLUX_ORG=an-organization-of-a-file\nINFLUX_BUCKET=a-bucket-of-a-file\n"
        "DATABASE_URL=postgresql://a-user:a-password@postgres:5432/a-database\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("COE_ENV_FILE", str(env_file))
    for name in VALID_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)

    configuration = get_settings()

    assert configuration.influx_url == "http://influx:8086"
    assert configuration.influx_token.get_secret_value() == "a-token-of-a-file"
    assert (
        configuration.database_url.get_secret_value()
        == "postgresql+asyncpg://a-user:a-password@postgres:5432/a-database"
    )


def test_the_token_of_influx_is_a_secret(valid_environment: pytest.MonkeyPatch) -> None:
    """The token never shows itself in a representation of the settings."""
    configuration = load_settings(env_file=None)

    assert configuration.influx_token.get_secret_value() == "a-token-of-a-test"
    assert "a-token-of-a-test" not in repr(configuration)


def test_the_origins_of_the_browser_are_read_as_a_list(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """A comma separated list is a list and not a JSON document."""
    valid_environment.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000, http://localhost:5173")

    configuration = load_settings(env_file=None)

    assert configuration.cors_allowed_origins == [
        "http://localhost:3000",
        "http://localhost:5173",
    ]


def test_the_url_of_influx_must_carry_a_scheme(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """A URL without a scheme is refused before the service reaches out."""
    valid_environment.setenv("INFLUX_URL", "localhost:8086")

    with pytest.raises(SettingsError):
        load_settings(env_file=None)


def test_the_application_is_not_built_without_a_configuration(
    clean_environment: pytest.MonkeyPatch,
    without_a_file: pytest.MonkeyPatch,
) -> None:
    """The application refuses to exist with a configuration that is invalid."""
    with pytest.raises(SettingsError):
        create_app()


def test_the_application_is_built_with_a_valid_configuration(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """A valid configuration builds an application that answers."""
    application = create_app(load_settings(env_file=None))

    assert application.state.settings.influx_bucket == "a-bucket-of-a-test"


def test_the_process_fails_clearly_without_a_configuration() -> None:
    """The import of the entry point stops the process when the values are absent.

    The check runs in a process of its own because the failure has to happen
    while the module is imported, which is what the server does.
    """
    environment = dict(os.environ)
    for name in VALID_ENVIRONMENT:
        environment.pop(name, None)
    # The file of the machine that runs the test is not read: the failure has
    # to come from the values and not from a file that happens to exist.
    environment["COE_ENV_FILE"] = str(PROJECT_ROOT / ".env.absent")
    environment["PYTHONPATH"] = str(PROJECT_ROOT)

    completed = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode != 0
    assert "INFLUX_URL" in completed.stderr
    assert ".env.example" in completed.stderr


def test_the_configuration_of_the_process_is_read_once(
    valid_environment: pytest.MonkeyPatch,
    without_a_file: pytest.MonkeyPatch,
) -> None:
    """The configuration of a running process does not change under it."""
    first = get_settings()
    valid_environment.setenv("INFLUX_BUCKET", "another-bucket-of-a-test")

    assert get_settings() is first
