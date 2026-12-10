"""The confirmations of the persistence of Node-RED.

The suite proves the rules of the flow without a broker: the confirmation is
handed to the service the way the transport hands it over, and everything the
service reads comes from the fixtures of the storage.

The contracts that are proved are the ones that the console depends on:

- a confirmation that is **invalid**, that describes a persistence that
  **failed**, that belongs to a tracker that the registry does not know or
  that is **not active** produces **no event at all**;
- a confirmation that was **already processed** produces no event either;
- the state of the tracker is read from the **storage** and never taken from
  the confirmation;
- an alert is registered **only** when the events of the storage describe one.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from app.adapters.database import CoeContext, Database
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.influx.schema import InfluxSchemaMapping
from app.adapters.mqtt.confirmations import (
    InvalidConfirmation,
    dev_eui_of_topic,
    parse_confirmation,
)
from app.api.realtime import AlertConnectionManager
from app.application.alerts import AlertService, RegisteredAlert
from app.application.confirmations import (
    ConfirmationService,
    Outcome,
    TrackerRefresh,
)
from app.application.incidents import IncidentService, RegisteredIncident
from app.config import Settings
from app.factory import create_app
from tests.influx_support import FakeInflux, load_fixture
from tests.websocket_support import WebSocketProbe

MAPPING = InfluxSchemaMapping()
IDENTITY = "AABBCCDDEEFF0011"
TOPIC = f"trackers/{IDENTITY}/data/saved"
SAVED_AT = "2026-11-27T10:12:30Z"

# The markers of the queries that the fake storage answers with.
LAST_VALUES = 'group(columns: ["_field"])'
LAST_POSITION = "exists r.latitude"
EVENTS = '_measurement == "Geolocalizadores_Eventos"'


def _telemetry(events: str = "events_history") -> InfluxTelemetryRepository:
    """The telemetry of the deployment, answered with the fixtures."""
    fake = FakeInflux()
    fake.answer(LAST_VALUES, load_fixture("last_values"))
    fake.answer(LAST_POSITION, load_fixture("last_position"))
    fake.answer(EVENTS, load_fixture(events))
    # The instants that every tracker reported, the last fix of the device
    # and the coordinates of that exact instant.
    fake.answer('group(columns: ["devEui", "_field"])', load_fixture("last_position"))
    fake.answer("r._value == 0", load_fixture("last_position_of_device"))
    fake.answer(
        "range(start: 2026-11-27T09:50:00Z",
        load_fixture("last_position_of_device"),
    )
    return InfluxTelemetryRepository(fake, MAPPING, bucket="GPS")


class FakePublisher:
    """The channel of the console, recorded."""

    def __init__(self) -> None:
        self.alerts: list[RegisteredAlert] = []
        self.refreshes: list[TrackerRefresh] = []
        self.incidents: list[RegisteredIncident] = []

    async def publish(self, alert: RegisteredAlert) -> None:
        """Records the alert that was persisted."""
        self.alerts.append(alert)

    async def publish_tracker_refresh(self, refresh: TrackerRefresh) -> None:
        """Records the refresh of the tracker."""
        self.refreshes.append(refresh)

    async def publish_incident(self, incident: RegisteredIncident) -> None:
        """Records the incident that was persisted."""
        self.incidents.append(incident)


def _payload(**overrides: Any) -> bytes:
    """The payload of a confirmation, as Node-RED publishes it."""
    document: dict[str, Any] = {
        "event": "data_saved",
        "status": "success",
        "devEui": IDENTITY,
        "deviceName": "COE T-1000 A (1)",
        "measurements": ["Geolocalizadores_LoRa"],
        "savedAt": SAVED_AT,
    }
    document.update(overrides)
    return json.dumps(document).encode("utf-8")


async def _seed_tracker(database: Database, *, is_active: bool = True) -> None:
    """Writes a tracker of the fleet of the COE."""
    async with database.session() as session:
        context = CoeContext.of(session)
        tracker = await context.trackers.create(IDENTITY, name="COE T-1000 A (1)")
        if not is_active:
            await context.trackers.set_active(tracker.id, False)


def _service(
    database: Database,
    telemetry: InfluxTelemetryRepository,
    publisher: FakePublisher,
) -> ConfirmationService:
    """The service of the confirmations, over the fixtures of the storage."""
    incidents = IncidentService(database, publisher)
    return ConfirmationService(
        database,
        telemetry,
        AlertService(database, telemetry, publisher, incidents=incidents),
        publisher,
        topic="trackers/+/data/saved",
        incidents=incidents,
    )


# --- The payload and the topic ---


def test_a_confirmation_is_read_with_its_identity_and_its_instant() -> None:
    """The confirmation carries the tracker and the instant of the persistence."""
    confirmation = parse_confirmation(_payload())

    assert confirmation.dev_eui == IDENTITY
    assert confirmation.device_name == "COE T-1000 A (1)"
    assert confirmation.saved_at == datetime(2026, 11, 27, 10, 12, 30, tzinfo=UTC)
    assert confirmation.measurements == ("Geolocalizadores_LoRa",)


def test_a_confirmation_accepts_the_snake_case_instant_of_node_red() -> None:
    """The deployed flow publishes its persistence instant in snake case."""
    confirmation = parse_confirmation(_payload(savedAt=None, saved_at=SAVED_AT))

    assert confirmation.saved_at == datetime(2026, 11, 27, 10, 12, 30, tzinfo=UTC)


def test_the_identity_of_the_confirmation_is_normalized() -> None:
    """The identity is the same whatever the case it arrives in."""
    confirmation = parse_confirmation(_payload(devEui="aa-bb-cc-dd-ee-ff-00-11"))

    assert confirmation.dev_eui == IDENTITY


def test_a_payload_that_is_not_a_json_document_is_refused() -> None:
    """A message that is not a JSON document is not a confirmation."""
    with pytest.raises(InvalidConfirmation):
        parse_confirmation(b"not a json document")


def test_a_message_that_is_not_a_confirmation_is_refused() -> None:
    """A message of another kind is not a confirmation."""
    with pytest.raises(InvalidConfirmation):
        parse_confirmation(_payload(event="something_else"))


def test_a_persistence_that_failed_is_refused() -> None:
    """A persistence that failed is not a confirmation."""
    with pytest.raises(InvalidConfirmation):
        parse_confirmation(_payload(status="failed"))


def test_a_confirmation_without_an_identity_is_refused() -> None:
    """A confirmation without a tracker is not a confirmation."""
    with pytest.raises(InvalidConfirmation):
        parse_confirmation(_payload(devEui=""))


def test_a_confirmation_without_an_instant_is_refused() -> None:
    """A confirmation without the instant of the persistence is not one."""
    with pytest.raises(InvalidConfirmation):
        parse_confirmation(_payload(savedAt="not an instant"))


def test_the_identity_is_read_from_the_level_of_the_wildcard() -> None:
    """The topic of the confirmation carries the identity of the tracker."""
    identity = dev_eui_of_topic(TOPIC, "trackers/+/data/saved")

    assert identity == IDENTITY


def test_a_topic_that_does_not_match_the_filter_has_no_identity() -> None:
    """A topic of another shape is not a confirmation of the service."""
    assert dev_eui_of_topic("trackers/other", "trackers/+/data/saved") is None
    assert dev_eui_of_topic(f"other/{IDENTITY}/data/saved", "trackers/+/data/saved") is None
    assert dev_eui_of_topic(TOPIC, "coe/+/data/saved") is None


def test_the_identity_of_a_topic_is_the_level_of_the_wildcard() -> None:
    """The identity of the topic is the level that the wildcard marks."""
    identity = dev_eui_of_topic("trackers/other/data/saved", "trackers/+/data/saved")

    assert identity == "OTHER"


def test_a_filter_without_a_wildcard_has_no_identity() -> None:
    """The identity of a confirmation is read from one place and not from two."""
    assert dev_eui_of_topic(TOPIC, "trackers/data/saved") is None


# --- The service ---


async def test_a_valid_confirmation_publishes_the_refresh_of_the_tracker(
    database: Database,
) -> None:
    """A confirmation of a tracker of the fleet publishes the state of it."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle(TOPIC, _payload())

    assert outcome.accepted is True
    assert outcome.outcome is Outcome.ACCEPTED
    assert len(publisher.refreshes) == 1
    refresh = publisher.refreshes[0]
    assert refresh.dev_eui == IDENTITY
    assert refresh.device_name == "COE T-1000 A (1)"
    assert refresh.saved_at == datetime(2026, 11, 27, 10, 12, 30, tzinfo=UTC)


async def test_the_state_of_the_tracker_is_read_from_the_storage(
    database: Database,
) -> None:
    """The values of the refresh come from InfluxDB and not from the payload."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    await service.handle(TOPIC, _payload(measurements={"battery": 999}))

    refresh = publisher.refreshes[0]
    values = {value.field_key: value.value for value in refresh.last_values}
    assert values == {"battery": 84.0, "latitude": -12.09066, "longitude": -77.0474}
    assert refresh.last_position is not None
    assert refresh.last_position.latitude == -12.09061
    assert refresh.last_position.longitude == -77.04731


async def test_a_confirmation_of_an_event_that_is_an_alert_registers_it(
    database: Database,
) -> None:
    """The events of the storage describe an SOS and the alert is registered."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle(TOPIC, _payload())

    assert outcome.accepted is True
    assert len(publisher.alerts) == 1
    alert = publisher.alerts[0]
    assert alert.alert.event_type == "sos"
    assert alert.alert.severity == "critical"
    assert alert.alert.occurred_at == datetime(2026, 11, 27, 10, 12, tzinfo=UTC)
    assert alert.alert.latitude == -12.0907
    assert alert.alert.longitude == -77.04742


async def test_a_confirmation_of_a_routine_persistence_registers_no_alert(
    database: Database,
) -> None:
    """A persistence with no event that is an alert produces no alert."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry("events_without_alert"), publisher)

    outcome = await service.handle(TOPIC, _payload(savedAt="2026-11-27T10:18:30Z"))

    assert outcome.accepted is True
    assert len(publisher.refreshes) == 1
    assert publisher.alerts == []


async def test_the_reports_of_an_alarm_are_one_incident(database: Database) -> None:
    """The confirmation of the persistence opens the incident of the alarm."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    await service.handle(TOPIC, _payload())

    assert len(publisher.incidents) == 1
    incident = publisher.incidents[0]
    assert incident.opened is True
    assert incident.incident.event_type == "sos"
    assert incident.incident.occurrences == 1


async def test_a_report_without_the_alarm_closes_the_incident(
    database: Database,
) -> None:
    """The tracker reports every minute: the silence of the alarm closes it.

    The confirmation of a routine persistence carries no alarm, and that is
    the news that the emergency of the tracker is over.
    """
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)
    await service.handle(TOPIC, _payload())

    # The next cycle of the tracker reports no alarm.
    routine = _service(database, _telemetry("events_without_alert"), publisher)
    await routine.handle(TOPIC, _payload(savedAt="2026-11-27T10:18:30Z"))

    closed = [item for item in publisher.incidents if item.incident.closed_at is not None]
    assert len(closed) == 1
    assert closed[0].incident.status == "closed"


async def test_the_application_closes_the_incident_when_the_alarm_stops(
    settings: Settings,
    database: Database,
) -> None:
    """The application wires the closing: the service is not left without it.

    The closing happens when a confirmation arrives **without** the alarm,
    and only the application knows which service of the incidents it uses.
    A service that was built without it leaves every incident open forever.
    """
    await _seed_tracker(database)
    publisher = FakePublisher()
    fake = FakeInflux()
    fake.answer(LAST_VALUES, load_fixture("last_values"))
    fake.answer(LAST_POSITION, load_fixture("last_position"))
    fake.answer(EVENTS, load_fixture("events_history"))
    telemetry = InfluxTelemetryRepository(fake, MAPPING, bucket="GPS")
    application = create_app(
        settings,
        database=database,
        telemetry=telemetry,
        realtime=publisher,
    )

    async with application.router.lifespan_context(application):
        await application.state.confirmation_service.handle(TOPIC, _payload())

        async with database.session() as session:
            context = CoeContext.of(session)
            opened = await context.incidents.find_open(IDENTITY, "sos")
        assert opened is not None

        # The next cycle of the tracker reports no alarm.
        fake.answer(EVENTS, load_fixture("events_without_alert"))
        await application.state.confirmation_service.handle(
            TOPIC,
            _payload(savedAt="2026-11-27T10:18:30Z"),
        )

        async with database.session() as session:
            context = CoeContext.of(session)
            still_open = await context.incidents.find_open(IDENTITY, "sos")

    assert still_open is None


async def test_a_confirmation_that_arrives_twice_is_not_published_twice(
    database: Database,
) -> None:
    """The delivery of MQTT is at least once and the console hears it once."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    first = await service.handle(TOPIC, _payload())
    second = await service.handle(TOPIC, _payload())

    assert first.accepted is True
    assert second.outcome is Outcome.DUPLICATE
    assert len(publisher.refreshes) == 1
    assert len(publisher.alerts) == 1


async def test_a_confirmation_of_an_inactive_tracker_is_ignored(
    database: Database,
) -> None:
    """A tracker that is not part of the active fleet produces no event."""
    await _seed_tracker(database, is_active=False)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle(TOPIC, _payload())

    assert outcome.outcome is Outcome.INACTIVE_TRACKER
    assert publisher.refreshes == []
    assert publisher.alerts == []


async def test_a_confirmation_of_an_unknown_tracker_is_ignored(
    database: Database,
) -> None:
    """A tracker that the registry of the COE does not know produces no event."""
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle(TOPIC, _payload())

    assert outcome.outcome is Outcome.UNKNOWN_TRACKER
    assert publisher.refreshes == []
    assert publisher.alerts == []


async def test_a_confirmation_whose_identity_does_not_agree_is_ignored(
    database: Database,
) -> None:
    """The identity of the topic and the one of the payload have to agree."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle(TOPIC, _payload(devEui="AABBCCDDEEFF9999"))

    assert outcome.outcome is Outcome.MISMATCHED_IDENTITY
    assert publisher.refreshes == []
    assert publisher.alerts == []


async def test_an_invalid_confirmation_is_ignored(database: Database) -> None:
    """A payload that is not a confirmation produces no event."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle(TOPIC, b"not a json document")

    assert outcome.outcome is Outcome.INVALID_PAYLOAD
    assert publisher.refreshes == []
    assert publisher.alerts == []


async def test_a_confirmation_of_another_topic_is_ignored(database: Database) -> None:
    """A topic that does not match the filter of the service is not a confirmation."""
    await _seed_tracker(database)
    publisher = FakePublisher()
    service = _service(database, _telemetry(), publisher)

    outcome = await service.handle("other/thing", _payload())

    assert outcome.outcome is Outcome.INVALID_TOPIC
    assert publisher.refreshes == []


# --- The channel ---


async def test_the_channel_carries_the_refresh_of_the_tracker(
    settings: Settings,
    database: Database,
) -> None:
    """The refresh of the tracker travels to the clients of the channel."""
    await _seed_tracker(database)
    manager = AlertConnectionManager()
    application = create_app(
        settings,
        database=database,
        telemetry=_telemetry(),
        realtime=manager,
    )

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            outcome = await application.state.confirmation_service.handle(TOPIC, _payload())
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    assert outcome.accepted is True
    assert message["type"] == "tracker.refreshed"
    tracker = message["tracker"]
    assert tracker["devEui"] == IDENTITY
    assert tracker["deviceName"] == "COE T-1000 A (1)"
    assert tracker["savedAt"] == "2026-11-27T10:12:30.000Z"
    values = {value["fieldKey"]: value["value"] for value in tracker["lastValues"]}
    assert values == {"battery": 84.0, "latitude": -12.09066, "longitude": -77.0474}
    assert tracker["lastPosition"]["latitude"] == -12.09061
    assert tracker["lastPosition"]["isGatewayLocation"] is False
