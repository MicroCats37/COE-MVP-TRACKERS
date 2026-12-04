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

from datetime import UTC, datetime

from app.adapters.influx.models import HistoryMode
from app.adapters.influx.schema import InfluxSchemaMapping

__all__ = [
    "MAX_FIELDS_PER_INSTANT",
    "render_events_history",
    "render_history",
    "render_last_position",
    "render_last_value",
    "render_last_values",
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


def _field_filter(fields: tuple[str, ...]) -> str:
    """The filter of the fields, or nothing when every field is wanted."""
    if not fields:
        return ""
    conditions = " or ".join(f"r._field == {_literal(name)}" for name in fields)
    return f"  |> filter(fn: (r) => {conditions})\n"


def _tag_filter(tag: str, value: str) -> str:
    """The filter of one tag."""
    return f"  |> filter(fn: (r) => r[{_literal(tag)}] == {_literal(value)})\n"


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
    query += '  |> last(column: "_time")\n'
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
    query += '  |> last(column: "_time")\n'
    return query


def render_last_positions(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    lookback_hours: int,
    of_device: bool | None = None,
) -> str:
    """The query of the last position of **every** tracker of the fleet.

    It is the query of one tracker with the identity left out: the rows are
    grouped by the tracker that reported them, so the whole fleet is read
    with one query instead of one per tracker.

    The `of_device` says **whose** position is asked for: `True` for the one
    that the tracker measured with its own GPS and `False` for the one that
    the gateway measured. `None` asks for either one, and it is the last
    report of the tracker, whoever measured it.
    """
    position_fields = (
        mapping.latitude_field,
        mapping.longitude_field,
        mapping.altitude_field,
        mapping.gateway_location_field,
    )
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_relative_instant(lookback_hours)})\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _field_filter(position_fields)
    # The identity of the tracker travels with the instant: grouping by the
    # instant alone would merge the trackers that reported at the same
    # moment, and the pivot would lose which position belongs to whom.
    query += f'  |> group(columns: ["_time", "{mapping.dev_eui_tag}"])\n'
    query += '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
    query += (
        f"  |> filter(fn: (r) => exists r.{mapping.latitude_field} "
        f"and exists r.{mapping.longitude_field})\n"
    )
    if of_device is not None:
        wanted = 0 if of_device else 1
        query += (
            f"  |> filter(fn: (r) => exists r.{mapping.gateway_location_field} "
            f"and r.{mapping.gateway_location_field} == {wanted})\n"
        )
    # One table per tracker, and the rows of every table sorted by their
    # instant: the last row of a tracker is its newest report.
    query += f'  |> group(columns: ["{mapping.dev_eui_tag}"])\n'
    query += '  |> sort(columns: ["_time"], desc: false)\n'
    query += '  |> last(column: "_time")\n'
    return query


def render_last_position(
    mapping: InfluxSchemaMapping,
    *,
    bucket: str,
    dev_eui: str,
    lookback_hours: int,
    of_device: bool | None = None,
) -> str:
    """The query of the last known position of a tracker.

    Only the instants that carry **both** coordinates are a position: the
    query keeps the ones that have the two and the adapter refuses the ones
    that have one of them.

    The `of_device` says **whose** position is asked for: `True` for the one
    that the tracker measured with its own GPS and `False` for the one that
    the gateway measured. `None` asks for either one, and it is the last
    report of the tracker, whoever measured it.
    """
    position_fields = (
        mapping.latitude_field,
        mapping.longitude_field,
        mapping.altitude_field,
        mapping.gateway_location_field,
    )
    query = f"from(bucket: {_literal(bucket)})\n"
    query += f"  |> range(start: {_relative_instant(lookback_hours)})\n"
    query += (
        f"  |> filter(fn: (r) => r._measurement == {_literal(mapping.telemetry_measurement)})\n"
    )
    query += _tag_filter(mapping.dev_eui_tag, dev_eui)
    query += _field_filter(position_fields)
    # Coordinates are individual field series. Grouping by their instant lets
    # pivot combine latitude and longitude from the same reported position.
    query += '  |> group(columns: ["_time"])\n'
    query += '  |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")\n'
    query += (
        f"  |> filter(fn: (r) => exists r.{mapping.latitude_field} "
        f"and exists r.{mapping.longitude_field})\n"
    )
    if of_device is not None:
        # The flag says who measured the position: `0` is the tracker and
        # `1` is the gateway. The row that does not carry the flag is
        # refused: a position without saying who measured it is a position
        # that nobody can trust.
        wanted = 0 if of_device else 1
        query += (
            f"  |> filter(fn: (r) => exists r.{mapping.gateway_location_field} "
            f"and r.{mapping.gateway_location_field} == {wanted})\n"
        )
    # `group` above creates one table per instant; merge them before choosing
    # the newest valid position across the complete lookback window.
    query += "  |> group(columns: [])\n"
    # The column of the last one is named: after the pivot the table does not
    # hold a `_value` column any more, and the default of `last()` is that
    # column.
    query += '  |> last(column: "_time")\n'
    return query
