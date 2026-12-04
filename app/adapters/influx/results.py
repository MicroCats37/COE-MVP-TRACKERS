"""The mapping of the rows of InfluxDB into the values of the adapter.

The rows of the storage are read here and nowhere else. The mapping keeps
two rules that the rest of the service depends on:

- a value that the storage did not measure is **absent**, not null, and
- an event keeps its shape: it is an event with an identity, a name, a type
  and the fields it carried, never a value folded into the series.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from app.adapters.influx.models import (
    VALUE_TYPE_BOOLEAN,
    VALUE_TYPE_NULL,
    VALUE_TYPE_NUMBER,
    VALUE_TYPE_STRING,
    VALUE_TYPE_UNKNOWN,
    LastValue,
    TelemetryEvent,
    TelemetryPoint,
    TelemetryRow,
    TrackerPosition,
)
from app.adapters.influx.schema import InfluxSchemaMapping

__all__ = [
    "map_events",
    "map_last_value",
    "map_last_values",
    "map_points",
    "map_position",
    "map_raw_rows",
    "value_type_of",
]

# The columns of the storage that are not telemetry: they describe the shape
# of the answer and not the data of a tracker.
_RESERVED_COLUMNS = frozenset({"result", "table", "_start", "_stop", "_time", "_measurement"})

# The instant that a row without one is compared with.
_OLDEST = datetime.min.replace(tzinfo=UTC)


def value_type_of(value: object) -> str:
    """The type of a value of the telemetry, as the consumer reads it."""
    if value is None:
        return VALUE_TYPE_NULL
    if isinstance(value, bool):
        return VALUE_TYPE_BOOLEAN
    if isinstance(value, (int, float)):
        return VALUE_TYPE_NUMBER
    if isinstance(value, str):
        return VALUE_TYPE_STRING
    return VALUE_TYPE_UNKNOWN


def _instant_of(row: Mapping[str, object]) -> datetime | None:
    """The instant of a row, aware and in UTC."""
    value = row.get("_time")
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _text_of(value: object) -> str | None:
    """A text of the telemetry."""
    if value is None:
        return None
    return str(value)


def _number_of(value: object) -> float | None:
    """A number of the telemetry."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _integer_of(value: object) -> int | None:
    """An integer of the telemetry."""
    number = _number_of(value)
    return None if number is None else int(number)


def _boolean_of(value: object) -> bool | None:
    """A flag of the telemetry."""
    if isinstance(value, bool):
        return value
    number = _number_of(value)
    return None if number is None else bool(number)


def _tags_of(row: Mapping[str, object], names: tuple[str, ...]) -> dict[str, str]:
    """The tags of a row, with the names the deployment uses."""
    tags: dict[str, str] = {}
    for name in names:
        value = row.get(name)
        if value is not None:
            tags[name] = str(value)
    return tags


def _measured_values(row: Mapping[str, object], excluded: tuple[str, ...]) -> dict[str, object]:
    """The values a row measured.

    A column that the storage did not fill in that instant is absent: the
    storage does not know that the tracker had a battery, it knows that it
    did not report one.
    """
    skip = _RESERVED_COLUMNS.union(excluded)
    return {
        key: value
        for key, value in row.items()
        if key not in skip and value is not None and not key.startswith("_")
    }


def map_points(
    rows: list[Mapping[str, object]], mapping: InfluxSchemaMapping
) -> list[TelemetryPoint]:
    """The series of a tracker, out of the pivoted rows of the storage.

    The storage answers with one table per type of value, so the same
    instant arrives in more than one row. The rows of an instant are merged
    into one point: a point carries every field that the tracker measured in
    that instant, whatever the type of the value was.
    """
    tag_names = (mapping.dev_eui_tag, mapping.device_name_tag)
    merged: dict[datetime, TelemetryPoint] = {}
    for row in rows:
        at = _instant_of(row)
        if at is None:
            continue
        point = merged.get(at)
        values = _measured_values(row, tag_names)
        tags = _tags_of(row, tag_names)
        if point is None:
            merged[at] = TelemetryPoint(at=at, values=values, tags=tags)
            continue
        merged[at] = TelemetryPoint(
            at=at,
            values={**point.values, **values},
            tags={**point.tags, **tags},
        )
    return [merged[at] for at in sorted(merged)]


def map_raw_rows(
    rows: list[Mapping[str, object]],
    mapping: InfluxSchemaMapping,
) -> list[TelemetryRow]:
    """The rows of the telemetry, exactly as the storage answered them."""
    tag_names = (mapping.dev_eui_tag, mapping.device_name_tag, mapping.event_type_tag)
    mapped: list[TelemetryRow] = []
    for row in rows:
        at = _instant_of(row)
        if at is None:
            continue
        mapped.append(
            TelemetryRow(
                at=at,
                measurement=str(row.get("_measurement") or ""),
                field=str(row.get("_field") or ""),
                value=row.get("_value"),
                tags=_tags_of(row, tag_names),
            )
        )
    return mapped


def map_events(
    rows: list[Mapping[str, object]], mapping: InfluxSchemaMapping
) -> list[TelemetryEvent]:
    """The structured events of a tracker, out of the pivoted rows.

    An event arrives in one row per type of value, and the rows of an event
    are merged into one: the identity of the event, its name and its type
    belong to the event and not to the row that carries them.
    """
    tag_names = (mapping.dev_eui_tag, mapping.device_name_tag, mapping.event_type_tag)
    merged: dict[tuple[datetime, str], TelemetryEvent] = {}
    for row in rows:
        at = _instant_of(row)
        if at is None:
            continue
        tags = _tags_of(row, tag_names)
        event_type = _text_of(row.get(mapping.event_type_field)) or tags.get(mapping.event_type_tag)
        key = (at, event_type or "")
        event = merged.get(key)
        values = _measured_values(
            row,
            (
                *tag_names,
                mapping.event_id_field,
                mapping.event_name_field,
                mapping.event_type_field,
            ),
        )
        if event is None:
            merged[key] = TelemetryEvent(
                at=at,
                event_id=_integer_of(row.get(mapping.event_id_field)),
                name=_text_of(row.get(mapping.event_name_field)),
                type=event_type,
                values=values,
                tags=tags,
            )
            continue
        merged[key] = TelemetryEvent(
            at=at,
            event_id=event.event_id
            if event.event_id is not None
            else _integer_of(row.get(mapping.event_id_field)),
            name=event.name
            if event.name is not None
            else _text_of(row.get(mapping.event_name_field)),
            type=event.type if event.type is not None else event_type,
            values={**event.values, **values},
            tags={**event.tags, **tags},
        )
    return [merged[key] for key in sorted(merged)]


def map_last_value(
    rows: list[Mapping[str, object]],
    mapping: InfluxSchemaMapping,
    field_key: str,
) -> LastValue:
    """The last value of a field, out of the rows of the storage.

    The storage answers with one table per group of tags, and every table
    carries its own last value: the last value is the newest of them.

    A field that was never measured answers with a null value and a null
    instant: the adapter does not invent a value to fill the answer.
    """
    if not rows:
        return LastValue(
            schema_ref=mapping.telemetry_measurement,
            field_key=field_key,
            value_type=VALUE_TYPE_NULL,
            value=None,
            at=None,
        )
    row = max(rows, key=lambda item: _instant_of(item) or _OLDEST)
    value = row.get("_value")
    return LastValue(
        schema_ref=mapping.telemetry_measurement,
        field_key=field_key,
        value_type=value_type_of(value),
        value=value,
        at=_instant_of(row),
    )


def map_last_values(
    rows: list[Mapping[str, object]], mapping: InfluxSchemaMapping
) -> tuple[LastValue, ...]:
    """The last value of every field that the storage answered with.

    The storage answers with one row per field and the rows carry the field
    they belong to. A row without a field is not a value of anything and it
    is left out.
    """
    values: list[LastValue] = []
    for row in rows:
        field = row.get("_field")
        if not isinstance(field, str) or not field:
            continue
        value = row.get("_value")
        values.append(
            LastValue(
                schema_ref=mapping.telemetry_measurement,
                field_key=field,
                value_type=value_type_of(value),
                value=value,
                at=_instant_of(row),
            )
        )
    return tuple(sorted(values, key=lambda value: value.field_key))


def map_position(
    rows: list[Mapping[str, object]],
    mapping: InfluxSchemaMapping,
    dev_eui: str,
) -> TrackerPosition | None:
    """The last known position of a tracker.

    A row that carries one coordinate and not the other is not a position:
    the adapter refuses it instead of placing a marker that no one measured.
    The position is the newest of the rows that are a position.
    """
    positions = [
        (
            row,
            _number_of(row.get(mapping.latitude_field)),
            _number_of(row.get(mapping.longitude_field)),
        )
        for row in rows
    ]
    valid = [item for item in positions if item[1] is not None and item[2] is not None]
    if not valid:
        return None
    row, latitude, longitude = max(valid, key=lambda item: _instant_of(item[0]) or _OLDEST)
    return TrackerPosition(
        dev_eui=dev_eui,
        latitude=latitude or 0.0,
        longitude=longitude or 0.0,
        altitude=_number_of(row.get(mapping.altitude_field)),
        is_gateway_location=_boolean_of(row.get(mapping.gateway_location_field)),
        at=_instant_of(row),
    )


def map_positions(
    rows: list[Mapping[str, object]],
    mapping: InfluxSchemaMapping,
) -> dict[str, TrackerPosition]:
    """The last known position of every tracker that the rows describe.

    The identity comes from the tag of the row, so the whole fleet is read
    with one query and every tracker keeps its own position.
    """
    grouped: dict[str, list[Mapping[str, object]]] = {}
    for row in rows:
        identity = row.get(mapping.dev_eui_tag)
        if not isinstance(identity, str) or not identity.strip():
            continue
        grouped.setdefault(identity.strip().lower(), []).append(row)

    positions: dict[str, TrackerPosition] = {}
    for identity, group in grouped.items():
        position = map_position(group, mapping, identity)
        if position is not None:
            positions[identity] = position
    return positions
