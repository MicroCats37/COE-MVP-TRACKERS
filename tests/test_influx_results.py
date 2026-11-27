"""The mapping of the rows of InfluxDB into the values of the adapter.

The mapping is where the storage stops being a table of rows and becomes the
values of the service. The suite proves the two rules that the rest of the
service depends on: a value that was not measured is absent, and an event
keeps its structure.
"""

from __future__ import annotations

from app.adapters.influx.models import (
    VALUE_TYPE_BOOLEAN,
    VALUE_TYPE_NULL,
    VALUE_TYPE_NUMBER,
    VALUE_TYPE_STRING,
)
from app.adapters.influx.results import (
    map_events,
    map_last_value,
    map_points,
    map_position,
    map_raw_rows,
    value_type_of,
)
from app.adapters.influx.schema import InfluxSchemaMapping
from tests.influx_support import load_fixture

MAPPING = InfluxSchemaMapping()


def test_a_point_carries_the_fields_it_measured() -> None:
    """A point is an instant with the values that the storage held in it."""
    points = map_points(load_fixture("series_history"), MAPPING)

    assert len(points) == 3
    first = points[0]
    assert first.values["latitude"] == -12.09074
    assert first.values["battery"] == 85.0
    assert first.tags == {"devEui": "aabbccddeeff0011", "deviceName": "COE T-1000 A (1)"}
    assert first.at.isoformat() == "2026-11-27T10:00:00+00:00"


def test_the_rows_of_an_instant_are_merged_into_one_point() -> None:
    """The storage answers with one table per type: the point carries them all.

    The number of the first point comes from the table of the numbers and
    the status of the data from the table of the texts. They are one point.
    """
    points = map_points(load_fixture("series_history"), MAPPING)

    assert points[0].values["data_status"] == "realtime"
    assert points[0].values["received_time"] == "2026-11-27T10:00:12.000Z"
    assert points[0].values["latitude"] == -12.09074


def test_a_field_that_was_not_measured_is_absent_and_not_null() -> None:
    """A column that the storage did not fill in is not a value of the point."""
    points = map_points(load_fixture("series_history"), MAPPING)

    assert "positioning_status" not in points[0].values
    assert "_measurement" not in points[0].values


def test_a_raw_row_carries_the_field_it_holds() -> None:
    """A raw row is the field of the storage and the value it holds."""
    rows = map_raw_rows(load_fixture("raw_history"), MAPPING)

    assert len(rows) == 7
    assert rows[0].field == "latitude"
    assert rows[0].value == -12.09074
    assert rows[0].measurement == "Geolocalizadores_LoRa"
    assert rows[0].tags["devEui"] == "aabbccddeeff0011"


def test_a_raw_row_keeps_the_type_of_its_value() -> None:
    """The raw mode does not turn the text of the storage into a number."""
    rows = map_raw_rows(load_fixture("raw_history"), MAPPING)

    assert rows[-1].field == "data_status"
    assert rows[-1].value == "cached"


def test_the_events_keep_their_structure() -> None:
    """An event is an event and not a value folded into the series.

    The identity of the event comes from the table of the numbers and its
    name from the table of the texts: they are one event.
    """
    events = map_events(load_fixture("events_history"), MAPPING)

    assert len(events) == 2
    sos = events[0]
    assert sos.event_id == 7
    assert sos.name == "SOS event."
    assert sos.type == "sos"
    assert sos.values["latitude"] == -12.0907
    assert sos.tags["eventType"] == "sos"


def test_the_last_value_answers_with_its_type_and_its_instant() -> None:
    """The last value carries the type of the value and the instant of it."""
    rows = load_fixture("last_value")

    value = map_last_value(rows, MAPPING, "battery")

    assert value.value == 84.0
    assert value.value_type == VALUE_TYPE_NUMBER
    assert value.field_key == "battery"
    assert value.schema_ref == "Geolocalizadores_LoRa"
    assert value.at is not None
    assert value.at.isoformat() == "2026-11-27T10:20:00+00:00"


def test_a_field_that_was_never_measured_answers_with_a_null_value() -> None:
    """A field without a value answers with a null and not with an invented one."""
    value = map_last_value([], MAPPING, "battery")

    assert value.value is None
    assert value.at is None
    assert value.value_type == VALUE_TYPE_NULL


def test_the_position_answers_with_the_two_coordinates_and_the_instant() -> None:
    """A position carries the latitude, the longitude and the instant."""
    position = map_position(load_fixture("last_position"), MAPPING, "aabbccddeeff0011")

    assert position is not None
    assert position.latitude == -12.09066
    assert position.longitude == -77.0474
    assert position.altitude == 2470.5
    assert position.is_gateway_location is True
    assert position.at is not None
    assert position.at.isoformat() == "2026-11-27T10:20:00+00:00"


def test_a_position_without_the_two_coordinates_is_not_a_position() -> None:
    """Half a position is not a position: the marker is refused."""
    rows = load_fixture("last_position")
    for row in rows:
        del row["longitude"]

    position = map_position(rows, MAPPING, "aabbccddeeff0011")

    assert position is None


def test_the_type_of_a_value_is_read_from_its_shape() -> None:
    """The type of a value is the one the consumer reads it with."""
    assert value_type_of(1.5) == VALUE_TYPE_NUMBER
    assert value_type_of("realtime") == VALUE_TYPE_STRING
    assert value_type_of(True) == VALUE_TYPE_BOOLEAN
    assert value_type_of(None) == VALUE_TYPE_NULL
