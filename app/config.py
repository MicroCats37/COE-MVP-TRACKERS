"""The typed configuration of the service.

The configuration is read **once**, when the process starts, and it is
**validated**: a mandatory value that is missing stops the process with an
explicit message instead of letting the service start half configured and
fail on the first request.

The values come from the environment and from the `.env` file of the service.
The environment wins over the file.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BeforeValidator,
    Field,
    SecretStr,
    ValidationError,
    ValidationInfo,
    field_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.adapters.database.engine import database_url
from app.adapters.mqtt.broker import DEFAULT_WEBSOCKET_PATH, parse_broker_url

__all__ = [
    "Settings",
    "SettingsError",
    "default_env_file",
    "get_settings",
    "load_settings",
]


def default_env_file() -> Path:
    """The file the configuration of the deployment is read from.

    The file is the `.env` next to the `pyproject.toml`. The path is absolute
    so the configuration is found no matter where the process was started
    from, and `COE_ENV_FILE` points it at another file when a deployment
    keeps its configuration somewhere else.

    The path is resolved on every call and not once at the import: a process
    that changes the variable before it reads the configuration reads the file
    it names.
    """
    override = os.environ.get("COE_ENV_FILE")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / ".env"


def _split_comma_separated(value: Any) -> Any:
    """Turns `a, b` into `["a", "b"]` and leaves every other value alone.

    The settings of pydantic read a complex value as JSON by default, which
    would make a comma separated list a configuration the operator has to
    quote and to escape. The `NoDecode` annotation of the field turns that
    decoding off and this function takes its place.
    """
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


CommaSeparatedList = Annotated[list[str], NoDecode, BeforeValidator(_split_comma_separated)]


class SettingsError(RuntimeError):
    """Raised when the configuration of the service is missing or invalid."""


class Settings(BaseSettings):
    """The configuration of the temporary COE service.

    Every field is typed and every mandatory field has no default: a missing
    value is a configuration error, not a value that happens to be empty.
    """

    model_config = SettingsConfigDict(
        case_sensitive=False,
        extra="ignore",
    )

    # --- The service ---
    app_name: str = "temporary-coe-api"
    environment: Literal["development", "test", "production"] = "development"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"

    # --- The server ---
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    # --- The browser ---
    cors_allowed_origins: CommaSeparatedList = Field(default_factory=list)

    # --- InfluxDB, the telemetry storage. The service only reads from it. ---
    influx_url: str
    influx_token: SecretStr
    influx_org: str
    influx_bucket: str
    influx_timeout_seconds: float = Field(default=10.0, gt=0)

    # --- The schema of the telemetry of InfluxDB. ---
    # The names of the measurements, of the tags and of the fields belong to
    # the deployment that writes the telemetry, not to the service. Every
    # value is optional: a deployment that names them differently overrides
    # only the name it changed and the rest keeps the documented default.
    influx_schema_telemetry_measurement: str | None = None
    influx_schema_events_measurement: str | None = None
    influx_schema_dev_eui_tag: str | None = None
    influx_schema_device_name_tag: str | None = None
    influx_schema_event_type_tag: str | None = None
    influx_schema_latitude_field: str | None = None
    influx_schema_longitude_field: str | None = None
    influx_schema_altitude_field: str | None = None
    influx_schema_battery_field: str | None = None
    influx_schema_gateway_location_field: str | None = None
    influx_schema_event_id_field: str | None = None
    influx_schema_event_name_field: str | None = None
    influx_schema_event_type_field: str | None = None

    # --- The windows of the reads of the telemetry. ---
    # The hours the service looks back for the last value of a field and for
    # the last known position of a tracker. A window that is too short hides
    # a tracker that stopped reporting; a window that is too long reads more
    # than the console needs.
    influx_last_value_lookback_hours: int = Field(default=168, ge=1)
    influx_position_lookback_hours: int = Field(default=8640, ge=1)
    # The largest number of instants that a history query may answer with.
    influx_history_max_limit: int = Field(default=1000, ge=1)

    # The seconds after which a tracker that stopped delivering values is
    # **offline**. The trackers of the COE report every minute, so a value
    # that is ten minutes late means that the tracker stopped talking.
    tracker_offline_after_seconds: int = Field(default=600, ge=30, le=86400)

    # --- The database of the context of the COE. ---
    # The URL of the database. The deployment reads from PostgreSQL and the
    # URL is `postgresql+asyncpg://user:password@host:5432/database`; a
    # developer that runs the service alone can point it at a SQLite file
    # with `sqlite+aiosqlite:///data/coe.sqlite3`.
    # The URL carries the password of the database, so it is a secret: it
    # never reaches a log and it never shows itself in a representation of
    # the settings.
    database_url: SecretStr

    # --- The file of the deployment that holds the perimeters. ---
    # The KMZ (or the KML) of the quebradas of the COE. The seed command
    # reads it and imports the polygons it holds; the service itself never
    # reads it. It is optional: the command takes the path as an argument
    # when the file of the deployment lives somewhere else.
    geofence_kmz_path: Path | None = None

    # --- MQTT, the confirmations of the persistence of Node-RED. ---
    # The URL of the broker **over WebSockets**: the scheme is `ws://` or
    # `wss://` and the path of the listener is read from the URL. The
    # broker is optional: a service without it does not receive the
    # confirmations and it says so when it starts.
    trigger_mqtt: str | None = None
    # The credentials of the broker. They are optional and they are secrets:
    # they never reach a log and they never travel in the URL.
    trigger_mqtt_username: str | None = None
    trigger_mqtt_password: SecretStr | None = None
    # The identity of the client of the service in the broker.
    mqtt_client_id: str = "temporary-coe-api"
    # The topic of the confirmations. The topic carries the identity of the
    # tracker in the level that the `+` marks.
    mqtt_confirmation_topic: str = "trackers/+/data/saved"
    # The quality of service of the subscription: a confirmation is delivered
    # at least once, and the service deduplicates what it receives.
    mqtt_confirmation_qos: int = Field(default=1, ge=0, le=2)
    # The path of the listener of the broker when the URL carries none.
    mqtt_websocket_path: str = DEFAULT_WEBSOCKET_PATH
    # The keepalive of the connection and the delay of the reconnection.
    mqtt_keepalive_seconds: int = Field(default=60, ge=10, le=3600)
    mqtt_reconnect_min_seconds: int = Field(default=1, ge=1, le=3600)
    mqtt_reconnect_max_seconds: int = Field(default=60, ge=1, le=3600)
    # The window, in seconds, that surrounds the instant of a persistence and
    # that holds the events that it may have produced.
    mqtt_confirmation_event_window_seconds: int = Field(default=300, ge=1, le=86400)

    # --- The grouping of the alerts into incidents. ---
    # The window, in seconds, that holds the reports of the same incident: a
    # report that arrives inside the window continues the incident that is
    # open and a report that arrives outside it opens another one. The window
    # is the time the operator is given to react, not a gap that separates
    # two emergencies.
    incident_window_seconds: int = Field(default=300, ge=1, le=86400)
    # The number of reports that confirm an incident: an incident that
    # reaches it is a sustained emergency and not a single report.
    incident_confirmation_threshold: int = Field(default=3, ge=1, le=100)

    @field_validator("api_prefix")
    @classmethod
    def _normalize_api_prefix(cls, value: str) -> str:
        """Reads the prefix of the routes with one shape.

        The prefix is either empty or a path that starts with a slash and
        ends without one, so the routers can mount it without guessing.
        """
        prefix = value.strip()
        if not prefix or prefix == "/":
            return ""
        if not prefix.startswith("/"):
            prefix = "/" + prefix
        return prefix.rstrip("/")

    @field_validator("influx_url")
    @classmethod
    def _normalize_influx_url(cls, value: str) -> str:
        """Reads the URL of InfluxDB with one shape.

        A URL without a scheme is a configuration mistake that would only
        surface as a connection failure much later, so it is refused here.
        """
        url = value.strip().rstrip("/")
        if not url:
            raise ValueError("the URL of InfluxDB is empty")
        if not url.startswith(("http://", "https://")):
            raise ValueError("the URL of InfluxDB must start with http:// or https://")
        return url

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: Any) -> Any:
        """Reads the URL of the database with the scheme that the engine needs.

        The service is asynchronous, so the driver of the URL is the one that
        opens the connection: `postgres://` and `postgresql://` become
        `postgresql+asyncpg://` and `sqlite://` becomes
        `sqlite+aiosqlite://`. A URL with another scheme is refused here and
        not at the first query.

        The message of the refusal never carries the URL: the URL carries the
        password of the database.
        """
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        if not isinstance(value, str):
            return value
        url = value.strip()
        if not url:
            raise ValueError("the URL of the database is empty")
        try:
            return database_url(url)
        except ValueError as error:
            raise ValueError(str(error)) from error

    @field_validator("geofence_kmz_path", mode="before")
    @classmethod
    def _empty_is_no_path(cls, value: Any) -> Any:
        """An empty value is the absence of the file, not the current folder.

        A path that is empty would point at the directory the process runs in,
        and a file of the deployment is never there.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("trigger_mqtt", mode="before")
    @classmethod
    def _empty_is_no_broker(cls, value: Any) -> Any:
        """An empty value is the absence of the broker, not a broken URL."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("trigger_mqtt")
    @classmethod
    def _validate_trigger_mqtt(cls, value: str | None) -> str | None:
        """Reads the URL of the broker of MQTT.

        The URL of the broker is a URL of **WebSockets**: a URL of `http://`
        is refused here and not at the first connection, because a
        configuration mistake that survives the startup is a mistake that the
        operator finds at 3 in the morning.

        The path of the listener is read from the URL: it is not written in
        the code, and a deployment whose broker listens on another path is
        configured the same way.
        """
        if value is None:
            return None
        try:
            parse_broker_url(value)
        except ValueError as error:
            raise ValueError(str(error)) from error
        return value.strip()

    @field_validator("mqtt_confirmation_topic")
    @classmethod
    def _validate_confirmation_topic(cls, value: str) -> str:
        """Reads the topic of the confirmations.

        The topic is a **filter** of MQTT with exactly one wildcard: the
        level that the wildcard marks is the identity of the tracker, and the
        service reads the identity of a confirmation from there and from
        nowhere else.
        """
        topic = value.strip()
        if not topic:
            raise ValueError("the topic of the confirmations is empty")
        levels = topic.split("/")
        wildcards = 0
        for index, level in enumerate(levels):
            if "+" in level and level != "+":
                raise ValueError("the wildcard of the topic is not a whole level")
            if "#" in level:
                if level != "#":
                    raise ValueError("the wildcard of the topic is not a whole level")
                if index != len(levels) - 1:
                    raise ValueError("the multi wildcard of the topic is the last level")
            if level == "+":
                wildcards += 1
        if wildcards != 1:
            raise ValueError("the topic of the confirmations must carry exactly one wildcard")
        return topic

    @field_validator("mqtt_websocket_path")
    @classmethod
    def _validate_websocket_path(cls, value: str) -> str:
        """The path of the listener of the broker is a path."""
        path = value.strip()
        if not path.startswith("/"):
            raise ValueError("the path of the listener of the broker must start with a slash")
        return path

    @field_validator("mqtt_reconnect_max_seconds")
    @classmethod
    def _validate_reconnect_window(cls, value: int, info: ValidationInfo) -> int:
        """The delay of the reconnection grows and never goes back."""
        minimum = info.data.get("mqtt_reconnect_min_seconds")
        if minimum is not None and value < minimum:
            raise ValueError("the maximum delay of the reconnection cannot be below the minimum")
        return value


def _describe(error: ValidationError) -> str:
    """Turns a validation error into a message an operator can act on.

    The problems are named with the name of the environment variable and not
    with the name of the field: the operator reads the file, and the file
    holds variables.
    """
    problems = "; ".join(
        f"{'.'.join(str(part).upper() for part in item['loc']) or 'CONFIGURATION'}: {item['msg']}"
        for item in error.errors()
    )
    return (
        "The configuration of the temporary COE service is invalid: "
        f"{problems}. Copy `.env.example` to `.env` and fill the missing values."
    )


def load_settings(env_file: Path | str | None = None, **overrides: Any) -> Settings:
    """Reads the configuration and validates it.

    The `env_file` argument is the file the values are read from. `None`
    reads the environment alone, which is what a test that wants a known
    configuration asks for.

    A missing or invalid value raises `SettingsError`: the process has to
    stop with a message that names the value, not with the stack of a
    library.
    """
    try:
        return Settings(_env_file=env_file, **overrides)
    except ValidationError as error:
        raise SettingsError(_describe(error)) from error


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The configuration of the process, read once and kept.

    The values come from the file of the deployment and from the
    environment, and the environment wins over the file.
    """
    return load_settings(env_file=default_env_file())
