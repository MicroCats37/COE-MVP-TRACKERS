"""The Flux that the adapter of InfluxDB reads the telemetry with.

The queries are **rendered**, not executed, here: a function of this module
turns the values of a request into the text of a query and nothing else
happens. The rendering is a pure function, so a test can prove the shape of
the query without an InfluxDB to answer it.

Every value that reaches the text of a query is escaped. The identity of a
tracker and the name of a field come from the consumer of the HTTP API, and a
value that is not escaped is a query that the consumer writes.

The queries **do not group** the rows. The storage answers with one table
per type of value, and the tables of the same tags are not the same table:
grouping them merges two schemas and the storage refuses the merge with
`schema collision: cannot group float and string types together`. The tables
are merged by the adapter instead, where a conflict of types is a value that
is kept and not an answer that fails.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.adapters.influx.models import HistoryMode
from app.adapters.influx.schema import InfluxSchemaMapping

__all__ = [
    "MAX_FIELDS_PER_INSTANT",
    "render_events_history",
    "render_history",
    "render_last_complete_device_fix",
    "render_last_complete_gateway_position",
    "render_last_positions",
    "render_last_value",
    "render_last_values",
    "render_position_at",
]

# The largest number of fields that one instant of the telemetry is expected
# to carry. It is the bound of the rows that the raw mode reads to answer a
# window of instants: an instant that carries more fields than this is
# truncated, and the limit is a safety net and not a promise.
MAX_FIELDS_PER_INSTANT = 32


def _literal(value: str) -> str:
    """A string literal of Flux.

    The backslash and the double quote are escaped, and nothing else is
    needed: a literal is a literal.
    """
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _instant(value: datetime) -> str:
    """An instant of Flux, in UTC.

    The instants of the service are aware and in UTC; the storage wants them
    in UTC and with the offset written out.
    """
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _relative_instant(hours: int) -> str:
    """A window of hours, relative to now, as Flux writes it."""
    return f"-{hours}h"


def _field_filter(fields: tuple[str, ...], *, indent: str = "  ") -> str:
    """The filter of the fields, or nothing when every field is wanted."""
    if not fields:
        return ""
    conditions = " or ".join(f"r._field == {_literal(name)}" for name in fields)
    return f"{indent}|> filter(fn: (r) => {conditions})\n"


def _tag_filter(tag: str, value: str, *, indent: str = "  ") -> str:
    """The filter of one tag."""
    return f"{indent}|> filter(fn: (r) => r[{_literal(tag)}] == {_literal(value)})\n"


def render_history(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    start: datetime,
    stop: datetime,
    fields: tuple[str, ...] = (),
    limit: int = 100,
    offset: int = 0,
    mode: HistoryMode = "series",
) -> str:
    """The query of the history of a tracker.

    The `series` mode pivots the rows of the storage into one row per
    instant, with one column per field. The `raw` mode does not pivot
    anything: it answers with the rows as they come.

    The limit of the query is the number of instants the window may hold, and
    the rows that the raw mode reads are bound by the number of fields an
    instant may carry.
    """
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_instant(start)}, stop: {_instant(stop)})\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += _field_filter(fields)

    if mode == "series":
        query += '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
        query += '  |> sort(columns: ["_time"], desc: false)\n'
        query += f"  |> limit(n: {offset + limit})\n"
        return query

    query += '  |> sort(columns: ["_time"], desc: false)\n'
    query += f"  |> limit(n: {(offset + limit) * MAX_FIELDS_PER_INSTANT})\n"
    return query


def render_events_history(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    start: datetime,
    stop: datetime,
    limit: int = 500,
) -> str:
    """The query of the structured events of a tracker.

    The events are pivoted as well: one event is one row with one column per
    field, and the list of events is built from those rows. The event type is
    a tag of the storage, so it is a column of the row and not a value.
    """
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_instant(start)}, stop: {_instant(stop)})\n"
    query += f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.events_measurement)})\n"
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
    query += '  |> sort(columns: ["_time"], desc: false)\n'
    query += f"  |> limit(n: {limit})\n"
    return query


def render_last_value(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    field_key: str,
    lookback_hours: int,
) -> str:
    """The query of the last value of a field of a tracker.

    The window of the query is a lookback: a value that is older than the
    window is not a last value, it is a value of the past.
    """
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_relative_instant(lookback_hours)})\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += f"  |> filter(fn: (r) => r._field == {_literal(field_key)})\n"
    query += "  |> last()\n"
    return query


def render_last_values(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    lookback_hours: int,
) -> str:
    """The query of the last value of **every** field of a tracker.

    The rows are grouped by the field and the last one of every group is
    kept: a tracker that measured its battery and its position at different
    instants has two last values and not one.

    The query does not name the fields: the deployment writes the ones that
    it writes and the adapter reads them all.
    """
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_relative_instant(lookback_hours)})\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += '  |> group(columns: ["_field"])\n'
    query += "  |> last()\n"
    return query


def render_last_positions(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    lookback_hours: int,
) -> str:
    """The last value of every series that the fleet reported.

    InfluxDB keeps one table per series, so ``last`` is pushed down to storage
    and returns only one row per series. The repository then chooses the newest
    row of every tracker as its last delivery without grouping or pivoting the
    historical window in memory.
    """
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_relative_instant(lookback_hours)})\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += "  |> last()\n"
    return query


def _complete_position(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    lookback_hours: int,
    before: datetime | None,
    flag: int,
) -> str:
    """The newest candidate instant for one source of a position.

    The source flag is one series, so ``last`` is pushed down to storage and
    never materializes the historical window. The repository reads the exact
    instant to validate that both coordinates are present and, when they are
    not, asks again with that instant as the exclusive upper bound.
    """
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_relative_instant(lookback_hours)}"
    if before is not None:
        query += f", stop: {_instant(before)}"
    query += ")\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += f"  |> filter(fn: (r) => r._field == {_literal(mapping.gateway_location_field)})\n"
    query += f"  |> filter(fn: (r) => r._value == {flag})\n"
    query += "  |> last()\n"
    return query


def render_last_complete_device_fix(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    lookback_hours: int,
    before: datetime | None = None,
) -> str:
    """The newest candidate for a position that the **device** reported."""
    return _complete_position(
        mapping,
        bucket=bucket,
        dev_eui=dev_eui,
        lookback_hours=lookback_hours,
        before=before,
        flag=0,
    )


def render_last_complete_gateway_position(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    lookback_hours: int,
    before: datetime | None = None,
) -> str:
    """The newest candidate for a position that the **gateway** reported."""
    return _complete_position(
        mapping,
        bucket=bucket,
        dev_eui=dev_eui,
        lookback_hours=lookback_hours,
        before=before,
        flag=1,
    )


def render_position_at(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    instant: datetime,
) -> str:
    """The query of the position of a tracker in one exact instant.

    The window is a millisecond wide: the answer is the point of that
    instant and nothing else.
    """
    position_fields = (
        mapping.latitude_field,
        mapping.longitude_field,
        mapping.altitude_field,
        mapping.gateway_location_field,
    )
    query = f"from(bucket: {_literal(bucket)})\n"
    query += (
        f"  |> range(start: {_instant(instant)}, "
        f"stop: {_instant(instant + timedelta(milliseconds=1))})\n"
    )
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += _field_filter(position_fields)
    query += '  |> group(columns: ["_time"])\n'
    query += '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
    return query
