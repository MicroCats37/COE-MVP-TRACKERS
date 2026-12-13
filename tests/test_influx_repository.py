"""The gateway of the telemetry of InfluxDB.

The suite answers with the fixtures of the storage and never reaches a
deployment: the gateway is proved with the rows that the storage returned
and with the queries that it rendered.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.influx.models import HistoryQuery
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.influx.schema import InfluxSchemaMapping
from app.errors import InvalidRequestError
from tests.influx_support import FakeInflux, ModeledInflux, TrackedInstant, load_fixture

MAPPING = InfluxSchemaMapping()
START = datetime(2026, 11, 27, 0, 0, tzinfo=UTC)
STOP = datetime(2026, 11, 28, 0, 0, tzinfo=UTC)
IDENTITY = "aabbccddeeff0011"


@pytest.fixture
def storage() -> FakeInflux:
    """The storage that answers with the fixtures of the test."""
    fake = FakeInflux()
    fake.answer_by_default(load_fixture("raw_history"))
    fake.answer("pivot(", load_fixture("series_history"))
    fake.answer(MAPPING.events_measurement, load_fixture("events_history"))
    fake.answer("exists r.latitude", load_fixture("last_position"))
    # The last value of every series, the last device candidate and the
    # coordinates of that exact instant.
    fake.answer(
        'r._measurement == "Geolocalizadores_LoRa")\n  |> last()',
        load_fixture("last_position"),
    )
    fake.answer("r._value == 0", load_fixture("last_position_of_device"))
    fake.answer(
        "range(start: 2026-11-27T09:50:00Z",
        load_fixture("last_position_of_device"),
    )
    fake.answer('r._field == "battery"', load_fixture("last_value"))
    return fake


@pytest.fixture
def repository(storage: FakeInflux) -> InfluxTelemetryRepository:
    """The gateway that reads the storage of the test."""
    return InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")


async def test_the_history_answers_with_the_series_of_the_window(
    repository: InfluxTelemetryRepository,
) -> None:
    """The history answers with the instants of the series."""
    result = await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=2)
    )

    assert len(result.points) == 2
    assert result.points[0].at.isoformat() == "2026-11-27T10:00:00+00:00"
    assert result.points[0].values["latitude"] == -12.09074
    assert result.mode == "series"


async def test_the_history_paginates_over_the_instants(
    repository: InfluxTelemetryRepository,
) -> None:
    """The pagination is a window of instants of the series."""
    result = await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=1, offset=1)
    )

    assert len(result.points) == 1
    assert result.points[0].at.isoformat() == "2026-11-27T10:10:00+00:00"
    assert result.offset == 1


async def test_the_history_answers_with_the_events_that_happened_in_the_window(
    repository: InfluxTelemetryRepository,
) -> None:
    """The events of the window are the ones that happened while it was open."""
    result = await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=3)
    )

    assert len(result.events) == 2
    assert result.events[0].type == "sos"
    assert result.events[1].type == "press_once"


async def test_a_window_without_instants_has_no_events(
    repository: InfluxTelemetryRepository,
) -> None:
    """A window of one instant does not carry the events of the others."""
    result = await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=1)
    )

    assert result.events == ()


async def test_the_raw_mode_answers_with_the_rows_of_the_storage(
    repository: InfluxTelemetryRepository,
) -> None:
    """The raw mode does not pivot anything: it answers with the rows."""
    result = await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="raw", limit=3)
    )

    assert result.mode == "raw"
    assert len(result.rows) == 7
    assert result.rows[0].field == "latitude"
    assert result.rows[0].value == -12.09074


async def test_the_raw_mode_paginates_over_the_instants_of_the_rows(
    repository: InfluxTelemetryRepository,
) -> None:
    """The raw mode answers with the rows of the instants of the window."""
    result = await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="raw", limit=1, offset=1)
    )

    assert len(result.rows) == 2
    assert result.rows[0].at.isoformat() == "2026-11-27T10:10:00+00:00"


async def test_the_history_does_not_ask_for_the_events_when_they_are_not_wanted(
    repository: InfluxTelemetryRepository,
    storage: FakeInflux,
) -> None:
    """A request that does not want the events does not read them."""
    await repository.history(
        HistoryQuery(
            dev_eui=IDENTITY,
            start=START,
            stop=STOP,
            mode="series",
            limit=2,
            include_events=False,
        )
    )

    assert len(storage.queries) == 1


async def test_the_events_are_read_for_the_span_of_the_window(
    repository: InfluxTelemetryRepository,
    storage: FakeInflux,
) -> None:
    """The events are the ones of the window and not the ones of the range."""
    await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=1)
    )

    events_query = storage.queries[1]
    assert "start: 2026-11-27T10:00:00Z" in events_query
    assert "stop: 2026-11-27T10:00:01Z" in events_query


async def test_the_range_of_the_events_of_a_window_of_one_instant_is_not_empty(
    repository: InfluxTelemetryRepository,
    storage: FakeInflux,
) -> None:
    """A window of one instant does not render a range that starts where it stops.

    The storage refuses an empty range, and a window of a single instant is
    a window that the console asks for all the time.
    """
    await repository.history(
        HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=1)
    )

    events_query = storage.queries[1]
    start = events_query.split("range(start: ")[1].split(",")[0]
    stop = events_query.split("stop: ")[1].split(")")[0]
    assert start != stop


async def test_the_last_value_answers_with_the_value_of_the_field(
    repository: InfluxTelemetryRepository,
) -> None:
    """The last value carries the value, its type and its instant."""
    value = await repository.last_value(IDENTITY, "battery")

    assert value.value == 84.0
    assert value.field_key == "battery"
    assert value.value_type == "number"
    assert value.at is not None


async def test_the_last_position_answers_with_the_position(
    repository: InfluxTelemetryRepository,
) -> None:
    """The last position carries the two coordinates and the instant."""
    position = await repository.last_position(IDENTITY)

    assert position is not None
    assert position.dev_eui == IDENTITY
    assert position.latitude == -12.09061
    assert position.longitude == -77.04731
    assert position.is_gateway_location is False


async def test_the_last_position_is_the_one_that_the_tracker_measured(
    repository: InfluxTelemetryRepository,
) -> None:
    """The position of the tracker is the one that the console reads.

    The gateway measures where **it** heard the tracker, not where the
    subject is: a position that the tracker measured with its own GPS is the
    position of the subject.
    """
    position = await repository.last_position(IDENTITY)

    assert position is not None
    assert position.is_gateway_location is False


async def test_the_position_of_the_gateway_is_the_fallback() -> None:
    """A tracker that never got a fix reports the position of the gateway."""
    fake = FakeInflux()
    # The tracker never got a fix of its own.
    fake.answer("r._value == 0", [])
    # The last complete position of the gateway, and the position of that
    # exact instant.
    fake.answer("r._value == 1", load_fixture("last_position_of_gateway"))
    fake.answer(
        "range(start: 2026-11-27T10:20:00Z",
        load_fixture("last_position_of_gateway"),
    )
    repository = InfluxTelemetryRepository(fake, MAPPING, bucket="GPS")

    position = await repository.last_position(IDENTITY)

    assert position is not None
    assert position.latitude == -12.09066
    assert position.longitude == -77.0474
    assert position.is_gateway_location is True


async def test_a_tracker_without_a_position_has_no_position() -> None:
    """A tracker that never reported a position has none."""
    repository = InfluxTelemetryRepository(FakeInflux(), MAPPING, bucket="GPS")

    position = await repository.last_position(IDENTITY)

    assert position is None


async def test_the_fix_of_the_device_is_the_newest_instant_with_a_whole_position() -> None:
    """The fix of the device carries the two coordinates and the flag.

    The fix is the newest instant that carries the **whole** position of the
    device, and not the newest instant that carries the flag: a tracker whose
    GNSS failed carries the flag and no coordinates at all.
    """
    fix = datetime(2026, 12, 10, 1, 34, 15, tzinfo=UTC)
    storage = ModeledInflux(
        (
            TrackedInstant(at=fix, latitude=-12.089605, longitude=-76.992984, gateway=0),
            TrackedInstant(at=datetime(2026, 12, 10, 14, 28, 38, tzinfo=UTC), gateway=0),
        )
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    position = await repository.last_position(IDENTITY)

    assert position is not None
    assert position.at == fix
    assert position.latitude == -12.089605
    assert position.longitude == -76.992984
    assert position.is_gateway_location is False
    assert position.altitude is None


async def test_many_rows_with_the_flag_and_no_coordinates_do_not_hide_the_fix() -> None:
    """The rows that carry the flag and no coordinates are not a position.

    The deployment writes the flag of the device on every row that carries a
    latitude, and a tracker whose GNSS failed writes it hundreds of times.
    The search asks for the whole position in one instant, so those rows do
    not hide the fix that came before them.
    """
    fix = datetime(2026, 12, 10, 1, 34, 15, tzinfo=UTC)
    instants = tuple(
        TrackedInstant(at=fix + timedelta(minutes=index), gateway=0) for index in range(1, 60)
    ) + (TrackedInstant(at=fix, latitude=-12.089605, longitude=-76.992984, gateway=0),)
    storage = ModeledInflux(instants)
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    position = await repository.last_position(IDENTITY)

    assert position is not None
    assert position.at == fix
    assert position.is_gateway_location is False
    # Every candidate lookup is a storage ``last`` and no query groups the
    # historical window in memory.
    searches = [
        query
        for query in storage.queries
        if 'r._field == "is_gateway_location"' in query and "|> last()" in query
    ]
    assert searches
    assert all("|> last()" in query for query in searches)
    assert all("group(" not in query and "count(" not in query for query in searches)


async def test_the_position_of_the_gateway_is_the_fallback_of_the_device() -> None:
    """A tracker that never got a fix reports the position of the gateway."""
    gateway = datetime(2026, 12, 13, 18, 24, 10, tzinfo=UTC)
    storage = ModeledInflux(
        (TrackedInstant(at=gateway, latitude=-12.09066, longitude=-77.0474, gateway=1),)
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    position = await repository.last_position(IDENTITY)

    assert position is not None
    assert position.at == gateway
    assert position.latitude == -12.09066
    assert position.is_gateway_location is True


async def test_a_tracker_without_a_whole_position_has_no_position() -> None:
    """A tracker that never reported a whole position has none."""
    storage = ModeledInflux(
        (TrackedInstant(at=datetime(2026, 12, 13, 18, 24, 10, tzinfo=UTC), gateway=0),)
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    position = await repository.last_position(IDENTITY)

    assert position is None


async def test_the_position_is_read_in_the_exact_instant_of_the_fix() -> None:
    """The coordinates and the flag come from the same point.

    The position is read with a window of a millisecond around the instant of
    the fix: a flag of one instant and the coordinates of another one would
    say that the tracker measured a position that it never measured.
    """
    fix = datetime(2026, 12, 10, 1, 34, 15, tzinfo=UTC)
    storage = ModeledInflux(
        (TrackedInstant(at=fix, latitude=-12.089605, longitude=-76.992984, gateway=0),)
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    await repository.last_position(IDENTITY)

    assert (
        "range(start: 2026-12-10T01:34:15Z, stop: 2026-12-10T01:34:15.001000Z)"
        in (storage.queries[1])
    )


async def test_the_position_of_one_tracker_does_not_read_the_whole_fleet() -> None:
    """The fleet is not read to answer for one tracker.

    The read of the fleet is one query and the read of every tracker is
    another one, and the confirmation of the persistence asks for one tracker
    at a time.
    """
    fix = datetime(2026, 12, 10, 1, 34, 15, tzinfo=UTC)
    storage = ModeledInflux(
        (TrackedInstant(at=fix, latitude=-12.089605, longitude=-76.992984, gateway=0),)
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    await repository.last_position(IDENTITY)

    assert len(storage.queries) == 2
    assert all('group(columns: ["devEui", "_field"])' not in query for query in storage.queries)


async def test_the_fleet_limits_concurrent_position_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fleet does not overwhelm the storage with every tracker at once."""
    storage = FakeInflux()
    storage.answer_by_default(
        [{MAPPING.dev_eui_tag: f"tracker-{index}", "_time": START} for index in range(12)]
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")
    active = 0
    peak = 0

    async def position_of(_identity: str) -> None:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1

    monkeypatch.setattr(repository, "_position_of", position_of)

    await repository.last_positions()

    assert peak == 4


async def test_the_position_is_searched_in_the_canonical_window() -> None:
    """The position of a tracker is searched in the canonical window.

    The window of the position is the one of the configuration, and the
    default of the service is the canonical one of 360 days.
    """
    fix = datetime(2026, 12, 10, 1, 34, 15, tzinfo=UTC)
    storage = ModeledInflux(
        (TrackedInstant(at=fix, latitude=-12.089605, longitude=-76.992984, gateway=0),)
    )
    repository = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")

    await repository.last_position(IDENTITY)

    assert "|> range(start: -8640h)" in storage.queries[0]


async def test_the_identity_is_folded_to_the_shape_the_telemetry_carries(
    repository: InfluxTelemetryRepository,
    storage: FakeInflux,
) -> None:
    """The tag of the storage carries the identity in lower case."""
    await repository.last_value("AA:BB:CC:DD:EE:FF:00:11", "battery")

    assert 'r["devEui"] == "aabbccddeeff0011"' in storage.queries[0]


async def test_an_identity_that_is_not_a_valid_one_is_refused(
    repository: InfluxTelemetryRepository,
) -> None:
    """An identity that is not one never reaches the storage."""
    with pytest.raises(InvalidRequestError):
        await repository.last_value("aabb; drop table", "battery")


async def test_a_field_that_is_not_a_valid_one_is_refused(
    repository: InfluxTelemetryRepository,
) -> None:
    """A key that is not one never reaches the storage."""
    with pytest.raises(InvalidRequestError):
        await repository.last_value(IDENTITY, 'battery" or true or "')


async def test_a_limit_that_is_too_large_is_refused(
    repository: InfluxTelemetryRepository,
) -> None:
    """The limit of the history is inside the boundary of the service."""
    with pytest.raises(InvalidRequestError):
        await repository.history(
            HistoryQuery(dev_eui=IDENTITY, start=START, stop=STOP, mode="series", limit=100_000)
        )


async def test_a_range_that_is_empty_is_refused(
    repository: InfluxTelemetryRepository,
) -> None:
    """A range that ends before it starts is not a range."""
    with pytest.raises(InvalidRequestError):
        await repository.history(
            HistoryQuery(dev_eui=IDENTITY, start=STOP, stop=START, mode="series", limit=10)
        )
