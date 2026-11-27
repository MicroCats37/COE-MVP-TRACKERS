"""The presenters of the telemetry: the history and the last value.

The history answers with **two** shapes and the mode is the literal that
tells them apart: the `series` mode answers with the instants of the window
and the `raw` mode answers with the rows of the storage. The two shapes are
never merged and the presenter never answers with a shape that the mode does
not declare.

The events keep their structure in both modes: an event is an event with its
identity, its name, its type and the fields it carried, and it is never a
value folded into the series.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.influx.models import (
    HistoryResult,
    LastValue,
    TelemetryEvent,
    TelemetryPoint,
    TelemetryRow,
)
from app.instants import iso_instant

__all__ = [
    "HistoryResponse",
    "LastValueResponse",
    "RawHistoryResponse",
    "SeriesHistoryResponse",
    "TelemetryEventResponse",
    "TelemetryPointResponse",
    "TelemetryRowResponse",
    "present_history",
    "present_last_value",
]


class TelemetryPointResponse(BaseModel):
    """One instant of the series of a tracker."""

    model_config = ConfigDict(populate_by_name=True)

    at: str
    values: dict[str, Any] = Field(default_factory=dict)


class TelemetryRowResponse(BaseModel):
    """One row of the telemetry, exactly as the storage answered it."""

    model_config = ConfigDict(populate_by_name=True)

    at: str
    measurement: str
    field: str
    value: Any = None
    tags: dict[str, str] = Field(default_factory=dict)


class TelemetryEventResponse(BaseModel):
    """One structured event of a tracker."""

    model_config = ConfigDict(populate_by_name=True)

    at: str
    event_id: int | None = Field(default=None, alias="eventId")
    name: str | None = None
    type: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)
    tags: dict[str, str] = Field(default_factory=dict)


class SeriesHistoryResponse(BaseModel):
    """The grouped history: the instants of the window."""

    model_config = ConfigDict(populate_by_name=True)

    mode: Literal["series"]
    points: list[TelemetryPointResponse]
    events: list[TelemetryEventResponse]
    limit: int
    offset: int


class RawHistoryResponse(BaseModel):
    """The raw export: the rows of the storage of the window."""

    model_config = ConfigDict(populate_by_name=True)

    mode: Literal["raw"]
    rows: list[TelemetryRowResponse]
    events: list[TelemetryEventResponse]
    limit: int
    offset: int


# The answer of the history is a **union that the mode tells apart**: the
# consumer reads the mode and it never finds a shape that the mode does not
# declare.
HistoryResponse = Annotated[
    SeriesHistoryResponse | RawHistoryResponse,
    Field(discriminator="mode"),
]


class LastValueResponse(BaseModel):
    """The last value of a field of a tracker.

    The shape is the explicit extension of this service: the reference of the
    schema the value comes from, the key of the field, the type of the value,
    the value itself and the instant it was measured in.
    """

    model_config = ConfigDict(populate_by_name=True)

    schema_ref: str = Field(alias="schemaRef")
    field_key: str = Field(alias="fieldKey")
    value_type: str = Field(alias="valueType")
    value: Any = None
    at: str | None = None


def present_point(point: TelemetryPoint) -> TelemetryPointResponse:
    """One instant of the series, as the consumer reads it."""
    return TelemetryPointResponse(at=iso_instant(point.at) or "", values=dict(point.values))


def present_row(row: TelemetryRow) -> TelemetryRowResponse:
    """One row of the storage, as the consumer reads it."""
    return TelemetryRowResponse(
        at=iso_instant(row.at) or "",
        measurement=row.measurement,
        field=row.field,
        value=row.value,
        tags=dict(row.tags),
    )


def present_event(event: TelemetryEvent) -> TelemetryEventResponse:
    """One structured event, as the consumer reads it."""
    return TelemetryEventResponse(
        at=iso_instant(event.at) or "",
        event_id=event.event_id,
        name=event.name,
        type=event.type,
        values=dict(event.values),
        tags=dict(event.tags),
    )


def present_history(result: HistoryResult) -> SeriesHistoryResponse | RawHistoryResponse:
    """The history of a tracker, in the mode that was asked for."""
    events = [present_event(event) for event in result.events]
    if result.mode == "raw":
        return RawHistoryResponse(
            mode="raw",
            rows=[present_row(row) for row in result.rows],
            events=events,
            limit=result.limit,
            offset=result.offset,
        )
    return SeriesHistoryResponse(
        mode="series",
        points=[present_point(point) for point in result.points],
        events=events,
        limit=result.limit,
        offset=result.offset,
    )


def present_last_value(value: LastValue) -> LastValueResponse:
    """The last value of a field, as the consumer reads it."""
    return LastValueResponse(
        schema_ref=value.schema_ref,
        field_key=value.field_key,
        value_type=value.value_type,
        value=value.value,
        at=iso_instant(value.at),
    )
