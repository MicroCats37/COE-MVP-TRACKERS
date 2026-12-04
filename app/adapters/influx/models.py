"""The values that the adapter of InfluxDB reads and answers with.

The adapter does not speak HTTP and it does not speak Flux in the rest of the
service: it answers with the values of this module and it receives queries
described by them. The presenters of Phase 4 shape them for the wire and the
routes read them; nothing else in the service knows what a table of InfluxDB
is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

__all__ = [
    "FluxRow",
    "HistoryMode",
    "HistoryQuery",
    "HistoryResult",
    "LastValue",
    "TelemetryEvent",
    "TelemetryPoint",
    "TelemetryRow",
    "TrackerPosition",
]

HistoryMode = Literal["series", "raw"]

# The type of a value of the telemetry, as the consumer of the last value
# reads it.
VALUE_TYPE_NUMBER = "number"
VALUE_TYPE_STRING = "string"
VALUE_TYPE_BOOLEAN = "boolean"
VALUE_TYPE_NULL = "null"
VALUE_TYPE_UNKNOWN = "unknown"


@dataclass(frozen=True)
class FluxRow:
    """One row of the answer of InfluxDB, with its columns as they came.

    The adapter never depends on the tables of the client of InfluxDB: it
    reads rows as mappings of columns. A test therefore describes an answer
    of the storage with plain data, and the mapping of the rows is the only
    place that has to know the shape of the answer.
    """

    values: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class HistoryQuery:
    """The history that the consumer asks for.

    The window of the query is a range of instants; the pagination is a
    window **of instants** over that range: the first `limit` instants after
    `offset` of the series, the oldest first.
    """

    dev_eui: str
    start: datetime
    stop: datetime
    mode: HistoryMode = "series"
    fields: tuple[str, ...] = ()
    include_events: bool = True
    limit: int = 100
    offset: int = 0


@dataclass(frozen=True)
class TelemetryPoint:
    """One instant of the series of a tracker.

    The point carries the fields it had in that instant. A field that was not
    measured in that instant is **absent** and not null: the storage does not
    know that the tracker had a battery, it knows that it did not report one.
    """

    at: datetime
    values: dict[str, object] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TelemetryRow:
    """One row of the telemetry, with the field it carries and its value.

    The raw mode answers with these rows: nothing is pivoted and nothing is
    interpreted, so the consumer sees the storage as it is.
    """

    at: datetime
    measurement: str
    field: str
    value: object = None
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TelemetryEvent:
    """One structured event of a tracker.

    The event keeps the shape it has in the storage: its identity, its name,
    its type and every other field it carried. The events are never flattened
    into the values of the series: they stay a list of events.
    """

    at: datetime
    event_id: int | None = None
    name: str | None = None
    type: str | None = None
    values: dict[str, object] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class HistoryResult:
    """The answer of a history query.

    The `points` are the series of the tracker and the `events` are the
    structured events of the window. The `rows` are the raw rows of the
    telemetry and they are only answered in the raw mode.
    """

    mode: HistoryMode
    points: tuple[TelemetryPoint, ...] = ()
    events: tuple[TelemetryEvent, ...] = ()
    rows: tuple[TelemetryRow, ...] = ()
    limit: int = 0
    offset: int = 0


@dataclass(frozen=True)
class LastValue:
    """The last value of a field of a tracker.

    The shape is the explicit extension of this service: the reference of the
    schema the value comes from, the key of the field, the type of the value,
    the value itself and the instant it was measured in. A field that was
    never measured answers with a null value and a null instant, and not
    with an invented one.
    """

    schema_ref: str
    field_key: str
    value_type: str = VALUE_TYPE_NULL
    value: object | None = None
    at: datetime | None = None


@dataclass(frozen=True)
class TrackerPosition:
    """The last known position of a tracker.

    The position carries both coordinates or none of them: a marker in the
    sea is worse than no marker at all. The instant is the one of the
    measurement, so the consumer can tell how old the position is.

    The `last_delivery_at` is the instant of the last value that the tracker
    **delivered**, and it is not the same fact as the instant of the
    position: the position that the tracker measured with its own GNSS can be
    older than the last value that it sent. The first says where the subject
    was and the second says whether it is talking now.
    """

    dev_eui: str
    latitude: float
    longitude: float
    altitude: float | None = None
    is_gateway_location: bool | None = None
    at: datetime | None = None
    last_delivery_at: datetime | None = None
