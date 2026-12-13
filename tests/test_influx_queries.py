"""The Flux that the adapter of InfluxDB reads the telemetry with.

The queries are pure functions of the values of a request, so the suite
proves their shape without an InfluxDB to answer them.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.adapters.influx.queries import (
    MAX_FIELDS_PER_INSTANT,
    render_events_history,
    render_history,
    render_last_complete_device_fix,
    render_last_complete_gateway_position,
    render_last_positions,
    render_last_value,
    render_position_at,
)
from app.adapters.influx.schema import InfluxSchemaMapping

MAPPING = InfluxSchemaMapping()
START = datetime(2026, 11, 27, 0, 0, tzinfo=UTC)
STOP = datetime(2026, 11, 28, 0, 0, tzinfo=UTC)


def _history(**overrides: object) -> str:
    values: dict[str, object] = {
        "bucket": "GPS",
        "dev_eui": "aabbccddeeff0011",
        "start": START,
        "stop": STOP,
    }
    values.update(overrides)
    return render_history(MAPPING, **values)  # type: ignore[arg-type]


def test_the_history_reads_the_bucket_the_range_and_the_measurement() -> None:
    """The query names the storage, the window of the instants and the data."""
    flux = _history()

    assert 'from(bucket: "GPS")' in flux
    assert "|> range(start: 2026-11-27T00:00:00Z, stop: 2026-11-28T00:00:00Z)" in flux
    assert 'r._measurement == "Geolocalizadores_LoRa"' in flux


def test_the_history_filters_the_identity_of_the_tracker() -> None:
    """The query reads the points of one tracker and not of the others."""
    flux = _history()

    assert 'r["devEui"] == "aabbccddeeff0011"' in flux


def test_the_history_filters_the_fields_that_were_asked_for() -> None:
    """The query reads the fields of the request and not the others."""
    flux = _history(fields=("latitude", "longitude"))

    assert 'r._field == "latitude" or r._field == "longitude"' in flux


def test_the_history_without_fields_does_not_filter_any_field() -> None:
    """A request that asks for no field reads every field."""
    assert "r._field ==" not in _history()


def test_the_series_mode_pivots_the_rows_into_one_row_per_instant() -> None:
    """The series mode turns the rows of the storage into instants."""
    flux = _history(mode="series")

    assert '|> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")' in flux
    assert '|> sort(columns: ["_time"], desc: false)' in flux


def test_the_series_mode_limits_the_instants_of_the_window() -> None:
    """The limit of the series mode is the number of instants of the window."""
    flux = _history(mode="series", limit=100, offset=20)

    assert "|> limit(n: 120)" in flux


def test_the_raw_mode_does_not_pivot_anything() -> None:
    """The raw mode answers with the rows as the storage has them."""
    flux = _history(mode="raw")

    assert "pivot(" not in flux
    assert '|> sort(columns: ["_time"], desc: false)' in flux


def test_the_raw_mode_bounds_the_rows_it_reads() -> None:
    """The raw mode reads more rows than instants, and it knows it."""
    flux = _history(mode="raw", limit=100, offset=20)

    assert f"|> limit(n: {120 * MAX_FIELDS_PER_INSTANT})" in flux


def test_the_events_are_read_from_the_measurement_of_the_events() -> None:
    """The events live in their own measurement of the storage."""
    flux = render_events_history(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        start=START,
        stop=STOP,
        limit=500,
    )

    assert 'r._measurement == "Geolocalizadores_Eventos"' in flux
    assert "|> limit(n: 500)" in flux
    assert '|> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")' in flux


def test_the_last_value_reads_the_field_and_the_window_of_the_lookback() -> None:
    """The last value is the last one of the window of the lookback."""
    flux = render_last_value(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        field_key="battery",
        lookback_hours=168,
    )

    assert "|> range(start: -168h)" in flux
    assert 'r._field == "battery"' in flux
    assert '|> last(column: "_time")' in flux


def test_the_last_positions_of_the_fleet_keep_the_two_coordinates() -> None:
    """The fleet answers with one row per instant that a tracker reported."""
    flux = render_last_positions(
        MAPPING,
        bucket="GPS",
        lookback_hours=8640,
    )

    assert "|> range(start: -8640h)" in flux
    assert '|> group(columns: ["devEui", "_field"])' in flux
    assert "|> last()" in flux
    assert '|> group(columns: ["devEui"])' in flux
    assert '|> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value")' in flux


def test_the_last_positions_of_the_fleet_do_not_pivot_the_whole_window() -> None:
    """The fleet reads the last value of every field and not every point.

    The pivot of the whole window is millions of rows and it does not
    answer in the time of the service.
    """
    flux = render_last_positions(
        MAPPING,
        bucket="GPS",
        lookback_hours=8640,
    )

    assert '|> group(columns: ["devEui", "_field"])' in flux
    assert flux.index("|> last()") < flux.index("|> pivot(")


def test_the_last_complete_fix_of_the_device_asks_for_the_whole_position() -> None:
    """The fix of the device carries the two coordinates and the flag.

    The flag of the device is written on every row that carries a latitude,
    even on the rows that carry no coordinates at all. The query asks for the
    instant that carries the flag **and** the two coordinates, so those rows
    are not fixes and they do not hide the fix that came before them.
    """
    flux = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )

    assert 'r._field == "latitude" or r._field == "longitude"' in flux
    assert 'r._field == "is_gateway_location"' in flux
    assert "r._value == 0" in flux
    assert '|> group(columns: ["_time"])' in flux
    assert '|> count(column: "_value")' in flux
    assert "r._value >= 3" in flux
    assert "  ]\n)\n  |> group" in flux
    assert "|> group(columns: [])" in flux
    assert '|> max(column: "_time")' in flux


def test_the_last_complete_position_of_the_gateway_asks_for_the_whole_position() -> None:
    """The position of the gateway carries the two coordinates and the flag."""
    flux = render_last_complete_gateway_position(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )

    assert 'r._field == "latitude" or r._field == "longitude"' in flux
    assert 'r._field == "is_gateway_location"' in flux
    assert "r._value == 1" in flux
    assert '|> count(column: "_value")' in flux
    assert "r._value >= 3" in flux


def test_the_fix_of_the_device_and_the_position_of_the_gateway_are_the_same_query() -> None:
    """The two queries differ only in the flag that they ask for."""
    device = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )
    gateway = render_last_complete_gateway_position(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )

    assert device.replace("r._value == 0", "r._value == 1") == gateway


def test_the_last_complete_fix_reads_the_canonical_window() -> None:
    """The position of a tracker is searched in the canonical window."""
    flux = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )

    assert "|> range(start: -8640h)" in flux


def test_the_last_complete_fix_does_not_pivot_the_window() -> None:
    """The window of the tracker is never pivoted.

    The pivot of the whole window is millions of rows and it does not answer
    in the time of the service.
    """
    flux = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )

    assert "pivot(" not in flux


def test_the_last_complete_fix_filters_the_identity_of_the_tracker() -> None:
    """The query reads the points of one tracker and not of the others."""
    flux = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
    )

    assert 'r["devEui"] == "aabbccddeeff0011"' in flux


def test_the_last_complete_fix_can_be_asked_before_an_instant() -> None:
    """The search of the fix can be bounded by an instant."""
    flux = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=8640,
        before=datetime(2026, 11, 27, 10, 20, tzinfo=UTC),
    )

    assert "stop: 2026-11-27T10:20:00Z" in flux


def test_the_position_of_an_instant_reads_a_millisecond() -> None:
    """The position of an instant is the point of that instant and nothing else."""
    flux = render_position_at(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        instant=datetime(2026, 11, 27, 10, 20, tzinfo=UTC),
    )

    assert "start: 2026-11-27T10:20:00Z, stop: 2026-11-27T10:20:00.001000Z" in flux
    assert 'r["devEui"] == "aabbccddeeff0011"' in flux


def test_a_value_that_is_not_an_identifier_is_escaped() -> None:
    """A value of the consumer never writes the query of the storage."""
    flux = _history(dev_eui='aabb" or true or "')

    assert 'r["devEui"] == "aabb\\" or true or \\""' in flux


def test_an_identity_that_is_not_a_valid_one_is_escaped_in_the_position() -> None:
    """The identity of the search of the position is escaped as well."""
    flux = render_last_complete_device_fix(
        MAPPING,
        bucket="GPS",
        dev_eui='aabb" or true or "',
        lookback_hours=8640,
    )

    assert 'r["devEui"] == "aabb\\" or true or \\""' in flux
