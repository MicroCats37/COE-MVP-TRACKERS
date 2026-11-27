"""The read-only adapter of InfluxDB.

InfluxDB owns the telemetry of the trackers. The service reads from it and
never writes to it.

The adapter is made of five parts, each of them with one reason to change:

- `schema`: the names of the measurements, of the tags and of the fields of
  the deployment, which are configuration and not code.
- `models`: the values that the adapter answers with.
- `queries`: the Flux that the adapter reads the telemetry with.
- `client`: the connection with the storage, behind a protocol.
- `results`: the mapping of the rows of the storage into the values.
- `repository`: the gateway that the rest of the service asks.
"""

from __future__ import annotations

from app.adapters.influx.client import FluxExecutor, InfluxQueryClient, create_influx_client
from app.adapters.influx.models import (
    FluxRow,
    HistoryMode,
    HistoryQuery,
    HistoryResult,
    LastValue,
    TelemetryEvent,
    TelemetryPoint,
    TelemetryRow,
    TrackerPosition,
)
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.influx.schema import InfluxSchemaMapping
from app.config import Settings

__all__ = [
    "FluxExecutor",
    "FluxRow",
    "HistoryMode",
    "HistoryQuery",
    "HistoryResult",
    "InfluxQueryClient",
    "InfluxSchemaMapping",
    "InfluxTelemetryRepository",
    "LastValue",
    "TelemetryEvent",
    "TelemetryPoint",
    "TelemetryRow",
    "TrackerPosition",
    "build_telemetry_repository",
    "create_influx_client",
]


def build_telemetry_repository(
    settings: Settings,
    executor: FluxExecutor,
) -> InfluxTelemetryRepository:
    """Builds the gateway of the telemetry from the configuration.

    The mapping of the schema of the deployment and the windows of the reads
    come from the configuration; the connection comes from the caller, so a
    test can hand a fake over the same gateway.
    """
    return InfluxTelemetryRepository(
        executor,
        InfluxSchemaMapping.from_settings(settings),
        bucket=settings.influx_bucket,
        last_value_lookback_hours=settings.influx_last_value_lookback_hours,
        position_lookback_hours=settings.influx_position_lookback_hours,
        max_limit=settings.influx_history_max_limit,
    )
