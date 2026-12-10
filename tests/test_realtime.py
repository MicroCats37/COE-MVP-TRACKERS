"""The realtime channel of the alerts of the COE.

The suite exercises the channel in two ways: the manager of the connections
on its own, with connections that record what they receive, and the channel
of the service through the protocol of ASGI, with the probe of the tests.

The contracts that are proved are the ones that the console depends on:

- the alert that was persisted travels to the clients of the channel;
- the message carries the **structured events as they are**: they stay an
  array and they keep their fields;
- the message never **invents** a position and never invents a geofence: an
  event without coordinates travels with null coordinates, without any
  geofence, and with the last known position apart and with its age.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from starlette.websockets import WebSocketDisconnect

from app.adapters.database import Database
from app.adapters.database.models import AlertEvent
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.influx.schema import InfluxSchemaMapping
from app.api.realtime import AlertConnectionManager
from app.application.alerts import (
    POSITION_SOURCE_EVENT,
    POSITION_SOURCE_LAST_KNOWN,
    AlertInput,
    GeofenceMatch,
    RegisteredAlert,
)
from app.config import Settings
from app.factory import create_app
from tests.influx_support import FakeInflux, load_fixture
from tests.websocket_support import WebSocketProbe

MAPPING = InfluxSchemaMapping()
IDENTITY = "AABBCCDDEEFF0011"
OCCURRED_AT = datetime(2026, 11, 27, 10, 12, tzinfo=UTC)

EVENTS = ({"eventId": 7, "name": "SOS event.", "type": "sos", "values": {"battery": 90}},)


class FakeWebSocket:
    """A connection of the manager that records what it receives."""

    def __init__(self, *, fails: bool = False) -> None:
        self.accepted = False
        self.fails = fails
        self.sent: list[str] = []

    async def accept(self) -> None:
        """Accepts the connection."""
        self.accepted = True

    async def send_text(self, message: str) -> None:
        """Receives the message, or fails when the connection is broken."""
        if self.fails:
            raise WebSocketDisconnect(1006)
        self.sent.append(message)


def _registered() -> RegisteredAlert:
    """An alert that was persisted, with the context that was resolved."""
    return RegisteredAlert(
        alert=AlertEvent(
            id=1,
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            latitude=-12.085,
            longitude=-77.045,
        ),
        geofence=GeofenceMatch(id=1, name="Zona Centro"),
        position_source=POSITION_SOURCE_EVENT,
        events=EVENTS,
    )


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


async def _wait_for_connections(manager: AlertConnectionManager, expected: int) -> None:
    """Waits for the channel to accept the connections of the test."""
    for _ in range(200):
        if manager.connections >= expected:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("The channel did not accept the connection of the test.")


async def test_the_manager_publishes_to_every_connection() -> None:
    """Every client that is listening receives the alert."""
    manager = AlertConnectionManager()
    first = FakeWebSocket()
    second = FakeWebSocket()

    await manager.connect(first)
    await manager.connect(second)
    await manager.publish(_registered())

    assert first.accepted is True
    assert len(first.sent) == 1
    assert len(second.sent) == 1
    message = json.loads(first.sent[0])
    assert message["type"] == "alert.created"
    assert message["alert"]["devEui"] == IDENTITY


async def test_a_connection_that_fails_is_dropped_and_the_others_still_receive() -> None:
    """One client that closed its browser is not the failure of the channel."""
    manager = AlertConnectionManager()
    broken = FakeWebSocket(fails=True)
    alive = FakeWebSocket()

    await manager.connect(broken)
    await manager.connect(alive)
    await manager.publish(_registered())

    assert manager.connections == 1
    assert len(alive.sent) == 1


async def test_the_channel_delivers_the_alert_that_was_persisted(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """The alert of the service travels to the clients of the channel."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(
                    dev_eui=IDENTITY,
                    event_type="sos",
                    occurred_at=OCCURRED_AT,
                    latitude=-12.085,
                    longitude=-77.045,
                    events=EVENTS,
                )
            )
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    assert message["type"] == "alert.created"
    alert = message["alert"]
    assert alert["id"] == 1
    assert alert["devEui"] == IDENTITY
    assert alert["eventType"] == "sos"
    assert alert["occurredAt"] == "2026-11-27T10:12:00.000Z"
    assert alert["latitude"] == -12.085
    assert alert["longitude"] == -77.045


async def test_the_message_keeps_the_structured_events_as_they_are(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """The events travel as an array and they keep their fields."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(
                    dev_eui=IDENTITY,
                    event_type="sos",
                    occurred_at=OCCURRED_AT,
                    events=EVENTS,
                )
            )
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    events = message["alert"]["events"]
    assert isinstance(events, list)
    assert events == [dict(EVENTS[0])]


async def test_the_events_of_an_alert_without_events_stay_an_array(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """An alert without events carries an empty array and not nothing."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
            )
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    assert message["alert"]["events"] == []


async def test_the_message_of_an_alert_without_a_position_invents_nothing(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """The coordinates and the geofence stay empty when the event had none."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
            )
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    alert = message["alert"]
    assert alert["latitude"] is None
    assert alert["longitude"] is None
    assert alert["geofenceId"] is None
    assert alert["geofenceName"] is None
    assert alert["positionSource"] == POSITION_SOURCE_LAST_KNOWN
    assert alert["lastKnownPosition"]["latitude"] == -12.09061
    assert alert["lastKnownPosition"]["at"] == "2026-11-27T09:50:00.000Z"
    assert alert["lastKnownPosition"]["ageSeconds"] is not None


async def test_the_channel_opens_the_incident_of_the_alert(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """The incident travels to the clients of the channel with its evidence."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
            )
            await probe.receive_text()
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    assert message["type"] == "incident.opened"
    incident = message["incident"]
    assert incident["devEui"] == IDENTITY
    assert incident["eventType"] == "sos"
    assert incident["occurrences"] == 1
    assert incident["confirmed"] is False
    assert len(incident["alerts"]) == 1
    assert incident["alerts"][0]["eventType"] == "sos"


async def test_the_channel_grows_the_incident_with_the_next_report(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """A report that repeats is an update of the incident and not a new one."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
            )
            await application.state.alert_service.register(
                AlertInput(
                    dev_eui=IDENTITY,
                    event_type="sos",
                    occurred_at=OCCURRED_AT + timedelta(minutes=1),
                )
            )
            # The alert travels first and the incident of it travels with it:
            # the client reads the raw fact and then the grouped one.
            await probe.receive_text()
            await probe.receive_text()
            await probe.receive_text()
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    assert message["type"] == "incident.updated"
    incident = message["incident"]
    assert incident["occurrences"] == 2
    assert len(incident["alerts"]) == 2


async def test_the_channel_carries_the_handling_of_an_incident(
    settings: Settings,
    database: Database,
    telemetry: InfluxTelemetryRepository,
) -> None:
    """The operator takes the incident and the channel says so."""
    manager = AlertConnectionManager()
    application = create_app(settings, database=database, telemetry=telemetry, realtime=manager)

    async with application.router.lifespan_context(application):
        probe = WebSocketProbe(application)
        await probe.open()
        try:
            await _wait_for_connections(manager, 1)
            await application.state.alert_service.register(
                AlertInput(dev_eui=IDENTITY, event_type="sos", occurred_at=OCCURRED_AT)
            )
            await probe.receive_text()
            await probe.receive_text()
            incident = await application.state.incident_service.handle(1)
            message = json.loads(await probe.receive_text())
        finally:
            await probe.close()

    assert message["type"] == "incident.handled"
    assert message["incident"]["handled"] is True
    assert message["incident"]["handledAt"] is not None
    assert message["incident"]["id"] == incident.incident.id
