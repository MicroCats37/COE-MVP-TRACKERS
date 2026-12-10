"""The registration of the alerts of the COE.

The suite exercises the service with the **fixtures** of the two storages:
the SQLite of the context is a file of the test and the InfluxDB of the
telemetry answers with the fixture of the last known position. No test of the
suite reaches a deployment and no test needs the seed of the context.

The contracts that are proved are the ones that the console depends on:

- an alert is **persisted before** it is published;
- the geofence of an alert is resolved **only** from the coordinates of the
  event;
- an event without coordinates does not get a position: the service answers
  with the last known position **and with the age of that position**, and the
  coordinates of the alert stay empty;
- the structured events travel as they are.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.adapters.database import CoeContext, Database
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.influx.schema import InfluxSchemaMapping
from app.application.alerts import (
    POSITION_SOURCE_EVENT,
    POSITION_SOURCE_LAST_KNOWN,
    POSITION_SOURCE_UNKNOWN,
    AlertInput,
    AlertService,
    RegisteredAlert,
)
from app.errors import InvalidRequestError
from tests.influx_support import FakeInflux, load_fixture

MAPPING = InfluxSchemaMapping()
IDENTITY = "AABBCCDDEEFF0011"

OCCURRED_AT = datetime(2026, 11, 27, 10, 12, tzinfo=UTC)

# The instant of the position of the fixture of the telemetry.
POSITION_AT = datetime(2026, 11, 27, 9, 50, tzinfo=UTC)

# The instant that the age of the position is measured from.
NOW = datetime(2026, 11, 27, 11, 0, tzinfo=UTC)

GEOMETRY = {
    "type": "Polygon",
    "coordinates": [
        [
            [-77.10, -12.10],
            [-77.00, -12.10],
            [-77.00, -12.00],
            [-77.10, -12.00],
            [-77.10, -12.10],
        ]
    ],
}


class RecordingPublisher:
    """The channel that records what it publishes.

    The publisher reads the database when it is called, so the test can prove
    that the alert was already written when it travelled to the clients.
    """

    def __init__(self, database: Database) -> None:
        self.published: list[RegisteredAlert] = []
        self.alerts_at_publication: list[int] = []
        self._database = database

    async def publish(self, alert: RegisteredAlert) -> None:
        """Records the alert and the state of the history of the alerts."""
        self.published.append(alert)
        async with self._database.session() as session:
            context = CoeContext.of(session)
            self.alerts_at_publication.append(len(await context.alerts.list_recent()))


@pytest.fixture
def publisher(database: Database) -> RecordingPublisher:
    """The channel of the test, that records what it publishes."""
    return RecordingPublisher(database)


@pytest.fixture
def telemetry() -> InfluxTelemetryRepository:
    """The telemetry that answers with the last known position of the fixture."""
    fake = FakeInflux()
    fake.answer("exists r.latitude", load_fixture("last_position"))
    # The instants that every tracker reported: the last value of every
    # field, the last fix of the device and the coordinates of that instant.
    fake.answer('group(columns: ["devEui", "_field"])', load_fixture("last_position"))
    fake.answer("r._value == 0", load_fixture("last_position_of_device"))
    fake.answer(
        "range(start: 2026-11-27T09:50:00Z",
        load_fixture("last_position_of_device"),
    )
    return InfluxTelemetryRepository(fake, MAPPING, bucket="GPS")


@pytest.fixture
def empty_telemetry() -> InfluxTelemetryRepository:
    """The telemetry that does not know any position."""
    return InfluxTelemetryRepository(FakeInflux(), MAPPING, bucket="GPS")


@pytest.fixture
async def fenced(database: Database) -> int:
    """A geofence of the COE and its identifier."""
    async with database.session() as session:
        context = CoeContext.of(session)
        geofence = await context.geofences.create("Zona Centro", GEOMETRY)
        return geofence.id


async def test_an_alert_with_a_position_is_matched_to_the_geofence_that_holds_it(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
    fenced: int,
) -> None:
    """The event that happened inside the fence is placed in the fence."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            latitude=-12.05,
            longitude=-77.05,
        )
    )

    assert registered.alert.geofence_id == fenced
    assert registered.geofence is not None
    assert registered.geofence.name == "Zona Centro"
    assert registered.position_source == POSITION_SOURCE_EVENT
    assert registered.alert.latitude == -12.05
    assert registered.alert.longitude == -77.05


async def test_an_alert_outside_of_every_geofence_has_no_geofence(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
    fenced: int,
) -> None:
    """An event that no fence holds is not placed in any of them."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            latitude=-12.50,
            longitude=-77.50,
        )
    )

    assert registered.alert.geofence_id is None
    assert registered.geofence is None
    assert registered.position_source == POSITION_SOURCE_EVENT


async def test_an_alert_without_a_position_is_persisted_without_a_position(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
    fenced: int,
) -> None:
    """An event without coordinates does not get a position of its own."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
    )

    assert registered.alert.latitude is None
    assert registered.alert.longitude is None
    assert registered.alert.geofence_id is None
    assert registered.geofence is None


async def test_an_alert_without_a_position_falls_back_to_the_last_known_position(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """The service answers with the last known position and with its age."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT), now=NOW
    )

    assert registered.position_source == POSITION_SOURCE_LAST_KNOWN
    assert registered.last_known_position is not None
    assert registered.last_known_position.latitude == -12.09061
    assert registered.last_known_position.longitude == -77.04731
    assert registered.last_known_position.at == POSITION_AT
    assert registered.last_known_position.age_seconds == 4200
    assert "1 hour" in (registered.alert.message or "")
    assert "2026-11-27T09:50:00.000Z" in (registered.alert.message or "")


async def test_the_fallback_never_fills_the_coordinates_of_the_alert(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """The last known position is the context and not the place of the event."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT), now=NOW
    )

    assert registered.alert.latitude is None
    assert registered.alert.longitude is None
    assert registered.alert.geofence_id is None
    payload = registered.alert.data or {}
    assert payload["lastKnownPosition"]["latitude"] == -12.09061
    assert payload["lastKnownPosition"]["ageSeconds"] == 4200


async def test_an_alert_without_a_position_and_without_a_last_known_position_says_so(
    database: Database,
    empty_telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """The absence of the position is explicit and it is not invented."""
    service = AlertService(database, empty_telemetry, publisher)

    registered = await service.register(
        AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT), now=NOW
    )

    assert registered.position_source == POSITION_SOURCE_UNKNOWN
    assert registered.last_known_position is None
    assert registered.alert.message == (
        "The alert carries no GPS coordinates and no last known position is available."
    )


async def test_the_message_of_the_producer_is_kept_and_the_age_is_appended(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """The note of the age joins the message of the producer."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            message="SOS of the tracker",
        ),
        now=NOW,
    )

    message = registered.alert.message or ""
    assert message.startswith("SOS of the tracker ")
    assert "1 hour" in message


async def test_the_alert_is_persisted_before_it_is_published(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """The history of the alerts survives a process that dies in between."""
    service = AlertService(database, telemetry, publisher)

    await service.register(AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT))

    assert len(publisher.published) == 1
    assert publisher.alerts_at_publication == [1]


async def test_the_structured_events_travel_as_they_are(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """The events of the decoder keep their fields and they stay an array."""
    service = AlertService(database, telemetry, publisher)
    events = ({"eventId": 7, "name": "SOS event.", "type": "sos", "values": {"battery": 90}},)

    registered = await service.register(
        AlertInput(
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            events=events,
        )
    )

    payload = registered.alert.data or {}
    assert payload["events"] == [dict(events[0])]
    assert registered.events == events


async def test_an_alert_with_half_a_position_is_refused(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """A latitude without a longitude is a malformed alert."""
    service = AlertService(database, telemetry, publisher)

    with pytest.raises(InvalidRequestError):
        await service.register(AlertInput(dev_eui=IDENTITY, event_type="sos", latitude=-12.09))

    assert publisher.published == []


async def test_the_tracker_of_the_registry_is_attached_to_the_alert(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """An alert of a tracker of the registry names it."""
    async with database.session() as session:
        context = CoeContext.of(session)
        tracker = await context.trackers.create(IDENTITY, name="Tracker Uno")
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
    )

    assert registered.alert.tracker_id == tracker.id


async def test_the_alert_of_an_unknown_tracker_is_persisted_without_a_tracker(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: RecordingPublisher,
) -> None:
    """An alert reports the identity of its subject even when it is unknown."""
    service = AlertService(database, telemetry, publisher)

    registered = await service.register(
        AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
    )

    assert registered.alert.tracker_id is None
    assert registered.alert.dev_eui == IDENTITY
