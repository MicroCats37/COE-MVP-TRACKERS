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
    render_last_position,
    render_last_value,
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


def test_the_last_position_keeps_the_instants_with_the_two_coordinates() -> None:
    """A position needs the latitude and the longitude."""
    flux = render_last_position(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=720,
    )

    assert "|> range(start: -720h)" in flux
    assert '|> group(columns: ["_time"])' in flux
    assert "exists r.latitude and exists r.longitude" in flux
    assert "|> group(columns: [])" in flux
    assert '|> last(column: "_time")' in flux


def test_the_last_position_asks_for_the_position_of_the_device() -> None:
    """The position that the tracker measured with its own GPS is asked for."""
    flux = render_last_position(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=720,
        of_device=True,
    )

    assert "exists r.is_gateway_location and r.is_gateway_location == 0" in flux


def test_the_last_position_asks_for_the_position_of_the_gateway() -> None:
    """The position that the gateway measured is asked for."""
    flux = render_last_position(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=720,
        of_device=False,
    )

    assert "exists r.is_gateway_location and r.is_gateway_location == 1" in flux


def test_the_last_position_of_either_one_does_not_ask_who_measured_it() -> None:
    """A position without saying who measured it is a position nobody can trust."""
    flux = render_last_position(
        MAPPING,
        bucket="GPS",
        dev_eui="aabbccddeeff0011",
        lookback_hours=720,
    )

    assert "is_gateway_location ==" not in flux


def test_a_value_that_is_not_an_identifier_is_escaped() -> None:
    """A value of the consumer never writes the query of the storage."""
    flux = _history(dev_eui='aabb" or true or "')

    assert 'r["devEui"] == "aabb\\" or true or \\""' in flux
