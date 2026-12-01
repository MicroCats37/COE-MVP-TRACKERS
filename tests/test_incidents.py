"""The incidents of the COE: the grouping of the alerts into facts.

The suite proves the contracts that the console depends on:

- the incident opens with the **first** report of its kind: a single SOS
  that is never repeated is still an emergency that the operator sees;
- the reports that arrive inside the window belong to the **same** incident
  and the incident grows instead of being replaced;
- the incident is **confirmed** when it reaches the threshold of the
  configuration;
- the report that arrives **without** the alarm closes the incident: the
  tracker keeps reporting every minute, and the silence of the alarm is
  told by the reports that arrive without it;
- the incident **carries** its alerts: the evidence travels with the fact,
  and the evidence is read from the alerts that point at the incident.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.database import CoeContext, Database
from app.adapters.database.models import (
    POSITION_SOURCE_EVENT,
    POSITION_SOURCE_LAST_KNOWN,
    POSITION_SOURCE_UNKNOWN,
    AlertEvent,
)
from app.application.incidents import IncidentService, RegisteredIncident
from app.errors import InvalidRequestError

IDENTITY = "AABBCCDDEEFF0011"
OCCURRED_AT = datetime(2026, 11, 27, 10, 12, tzinfo=UTC)

# The window that holds the reports of the same incident.
WINDOW = timedelta(minutes=5)

# The number of reports that confirm an incident.
THRESHOLD = 3


@pytest.fixture
async def tracker_id(database: Database) -> int:
    """The tracker of the fleet that the incidents are about."""
    async with database.session() as session:
        context = CoeContext.of(session)
        tracker = await context.trackers.create(IDENTITY, name="COE T-1000 A (1)")
        return tracker.id


def _service(database: Database, publisher: object | None = None) -> IncidentService:
    """The service of the incidents, over the database of the test."""
    return IncidentService(
        database,
        publisher,  # type: ignore[arg-type]
        window_seconds=int(WINDOW.total_seconds()),
        confirmation_threshold=THRESHOLD,
    )


async def _register(
    service: IncidentService,
    database: Database,
    occurred_at: datetime,
    alert_id: int,
    *,
    tracker: int,
    event_type: str = "sos",
) -> RegisteredIncident:
    """Registers a report of the tracker and attaches it to its incident.

    The flow is the one of the service: the incident is opened, the alert
    is written with the identifier of the incident and the occurrence is
    counted.
    """
    incident_id, opened = await service.open(
        dev_eui=IDENTITY,
        event_type=event_type,
        occurred_at=occurred_at,
        tracker_id=tracker,
        severity="critical",
        message="SOS event.",
        latitude=-12.09066,
        longitude=-77.0474,
    )
    assert incident_id is not None

    async with database.session() as session:
        context = CoeContext.of(session)
        await context.alerts.create(
            IDENTITY,
            event_type,
            occurred_at=occurred_at,
            tracker_id=tracker,
            severity="critical",
            message="SOS event.",
            latitude=-12.09066,
            longitude=-77.0474,
            incident_id=incident_id,
        )

    return await service.record(
        incident_id,
        occurred_at=occurred_at,
        opened=opened,
        severity="critical",
        message="SOS event.",
        latitude=-12.09066,
        longitude=-77.0474,
    )


async def test_the_first_report_opens_the_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """A single SOS that is never repeated is an incident the operator sees."""
    service = _service(database)

    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    assert registered.opened is True
    assert registered.incident.occurrences == 1
    assert registered.incident.status == "open"
    assert registered.incident.confirmed_at is None
    assert registered.incident.first_occurred_at == OCCURRED_AT
    assert registered.incident.last_occurred_at == OCCURRED_AT


async def test_the_incident_carries_its_alerts(
    database: Database,
    tracker_id: int,
) -> None:
    """The evidence of the incident travels with the incident."""
    service = _service(database)

    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    assert len(registered.alerts) == 1
    assert registered.alerts[0].event_type == "sos"
    assert registered.alerts[0].incident_id == registered.incident.id


async def test_the_alert_points_at_its_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """The link lives in the alert: the evidence is read from the alerts."""
    service = _service(database)

    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    async with database.session() as session:
        context = CoeContext.of(session)
        alerts = await context.alerts.list_by_incident(registered.incident.id)

    assert len(alerts) == 1
    assert alerts[0].id == registered.alerts[0].id


async def test_the_alert_answers_with_the_incident_it_belongs_to(
    database: Database,
    tracker_id: int,
) -> None:
    """The consumer reads the grouping from the alert itself."""
    service = _service(database)

    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    async with database.session() as session:
        context = CoeContext.of(session)
        alerts = await context.alerts.list_by_dev_eui(IDENTITY)

    assert len(alerts) == 1
    assert alerts[0].incident_id == registered.incident.id


async def test_the_reports_inside_the_window_are_the_same_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """Three reports of the same alarm are one incident and not three."""
    service = _service(database)

    first = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    second = await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=1),
        2,
        tracker=tracker_id,
    )
    third = await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=2),
        3,
        tracker=tracker_id,
    )

    assert second.incident.id == first.incident.id
    assert third.incident.id == first.incident.id
    assert third.incident.occurrences == 3
    assert len(third.alerts) == 3


async def test_the_incident_is_confirmed_when_it_reaches_the_threshold(
    database: Database,
    tracker_id: int,
) -> None:
    """The threshold is what tells a sustained emergency from a report."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=1),
        2,
        tracker=tracker_id,
    )
    confirmed = await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=2),
        3,
        tracker=tracker_id,
    )

    assert confirmed.incident.confirmed_at is not None
    assert confirmed.incident.confirmed_at == OCCURRED_AT + timedelta(minutes=2)


async def test_the_incident_is_not_confirmed_before_the_threshold(
    database: Database,
    tracker_id: int,
) -> None:
    """Two reports are not yet a sustained emergency."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    second = await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=1),
        2,
        tracker=tracker_id,
    )

    assert second.incident.confirmed_at is None


async def test_a_report_without_the_alarm_closes_the_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """The tracker reports every minute: the silence of the alarm is a report."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    closed = await service.close_without_report(
        dev_eui=IDENTITY,
        reported_types=frozenset(),
    )

    assert len(closed) == 1
    assert closed[0].incident.closed_at is not None
    assert closed[0].incident.status == "closed"


async def test_a_report_of_the_alarm_keeps_the_incident_open(
    database: Database,
    tracker_id: int,
) -> None:
    """An incident whose alarm is still reported stays open."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    closed = await service.close_without_report(
        dev_eui=IDENTITY,
        reported_types=frozenset({"sos"}),
    )

    assert closed == []

    async with database.session() as session:
        context = CoeContext.of(session)
        opened = await context.incidents.find_open(IDENTITY, "sos")

    assert opened is not None


async def test_the_alarm_that_resumes_opens_another_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """The emergency that ended and the one that starts are two facts."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    await service.close_without_report(dev_eui=IDENTITY, reported_types=frozenset())
    resumed = await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=10),
        2,
        tracker=tracker_id,
    )

    assert resumed.opened is True
    assert resumed.incident.occurrences == 1


async def test_a_report_after_the_window_opens_another_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """A report that arrives after the window is another emergency."""
    service = _service(database)

    first = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    late = await _register(
        service,
        database,
        OCCURRED_AT + timedelta(minutes=30),
        2,
        tracker=tracker_id,
    )

    assert late.opened is True
    assert late.incident.id != first.incident.id


async def test_two_trackers_have_two_incidents(
    database: Database,
    tracker_id: int,
) -> None:
    """The incident of a tracker is not the incident of another one."""
    service = _service(database)

    first = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    other, opened = await service.open(
        dev_eui="AABBCCDDEEFF0022",
        event_type="sos",
        occurred_at=OCCURRED_AT,
    )

    assert opened is True
    assert other is not None
    assert other != first.incident.id


async def test_two_kinds_of_event_have_two_incidents(
    database: Database,
    tracker_id: int,
) -> None:
    """The SOS of a tracker and its shock are two facts."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    shock, opened = await service.open(
        dev_eui=IDENTITY,
        event_type="shock",
        occurred_at=OCCURRED_AT,
    )

    assert opened is True
    assert shock is not None


async def test_the_incident_is_closed_when_its_reports_stop(
    database: Database,
    tracker_id: int,
) -> None:
    """An incident that is not reported any more is over."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    closed = await service.close_stale(now=OCCURRED_AT + timedelta(hours=1))

    assert len(closed) == 1
    assert closed[0].incident.closed_at is not None


async def test_an_incident_that_is_reported_is_not_closed(
    database: Database,
    tracker_id: int,
) -> None:
    """A report that arrived recently keeps the incident alive."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    closed = await service.close_stale(now=OCCURRED_AT + timedelta(minutes=1))

    assert closed == []


async def test_the_incident_carries_the_position_of_the_last_report(
    database: Database,
    tracker_id: int,
) -> None:
    """The position of the incident is where the subject is now."""
    service = _service(database)

    await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)
    incident_id, _ = await service.open(
        dev_eui=IDENTITY,
        event_type="sos",
        occurred_at=OCCURRED_AT + timedelta(minutes=1),
    )
    assert incident_id is not None
    await service.record(
        incident_id,
        occurred_at=OCCURRED_AT + timedelta(minutes=1),
        latitude=-12.0,
        longitude=-77.0,
    )

    async with database.session() as session:
        context = CoeContext.of(session)
        opened = await context.incidents.find_open(IDENTITY, "sos")

    assert opened is not None
    assert opened.latitude == -12.0
    assert opened.longitude == -77.0


async def test_an_incident_refuses_half_a_position(
    database: Database,
    tracker_id: int,
) -> None:
    """Half a position is refused before the write."""
    service = _service(database)

    with pytest.raises(InvalidRequestError):
        await service.open(
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            latitude=-12.09066,
            longitude=None,
        )


async def test_an_alert_without_an_incident_is_allowed(
    database: Database,
    tracker_id: int,
) -> None:
    """The incident is optional: an alert may belong to none."""
    async with database.session() as session:
        context = CoeContext.of(session)
        alert = await context.alerts.create(
            IDENTITY,
            "sos",
            occurred_at=OCCURRED_AT,
            tracker_id=tracker_id,
        )

    assert alert.incident_id is None
    assert isinstance(alert, AlertEvent)


async def test_an_incident_that_nobody_attended_is_not_handled(
    database: Database,
    tracker_id: int,
) -> None:
    """The handling is optional: an incident nobody took is not handled."""
    service = _service(database)

    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    assert registered.incident.handled_at is None


async def test_the_handling_of_an_incident_says_when_it_happened(
    database: Database,
    tracker_id: int,
) -> None:
    """The operator takes the incident and the instant of it is kept."""
    service = _service(database)
    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    handled = await service.handle(
        registered.incident.id,
        at=OCCURRED_AT + timedelta(minutes=5),
    )

    assert handled.incident.handled_at == OCCURRED_AT + timedelta(minutes=5)
    assert handled.handled is True


async def test_the_handling_of_an_incident_is_idempotent(
    database: Database,
    tracker_id: int,
) -> None:
    """An incident that was already attended keeps the instant in which it was."""
    service = _service(database)
    registered = await _register(service, database, OCCURRED_AT, 1, tracker=tracker_id)

    await service.handle(registered.incident.id, at=OCCURRED_AT + timedelta(minutes=5))
    again = await service.handle(registered.incident.id, at=OCCURRED_AT + timedelta(minutes=9))

    assert again.incident.handled_at == OCCURRED_AT + timedelta(minutes=5)


async def test_the_handling_of_an_incident_that_does_not_exist_fails(
    database: Database,
    tracker_id: int,
) -> None:
    """An incident that the registry does not know does not exist."""
    from app.errors import ResourceNotFoundError

    service = _service(database)

    with pytest.raises(ResourceNotFoundError):
        await service.handle(9999)


async def test_the_incident_carries_the_last_known_position(
    database: Database,
    tracker_id: int,
) -> None:
    """A report without coordinates does not leave the incident without a place.

    The SOS that arrives without a position — the GNSS failed, the tracker
    is indoors — still leaves the operator with somewhere to send help: the
    last known position of the tracker, with the age of the measure.
    """
    service = _service(database)

    incident_id, _ = await service.open(
        dev_eui=IDENTITY,
        event_type="sos",
        occurred_at=OCCURRED_AT,
        tracker_id=tracker_id,
        position_source=POSITION_SOURCE_LAST_KNOWN,
        last_known_position={
            "latitude": -12.09066,
            "longitude": -77.0474,
            "at": "2026-11-27T10:20:00.000Z",
            "ageSeconds": 480,
        },
    )
    assert incident_id is not None

    async with database.session() as session:
        context = CoeContext.of(session)
        incident = await context.incidents.get_by_id(incident_id)

    assert incident is not None
    assert incident.position_source == POSITION_SOURCE_LAST_KNOWN
    assert incident.last_known_position is not None
    assert incident.last_known_position["latitude"] == -12.09066
    assert incident.last_known_position["ageSeconds"] == 480


async def test_a_report_without_coordinates_keeps_the_position_of_the_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """A report that came without a position does not erase the one that was."""
    service = _service(database)

    incident_id, _ = await service.open(
        dev_eui=IDENTITY,
        event_type="sos",
        occurred_at=OCCURRED_AT,
        tracker_id=tracker_id,
        latitude=-12.09066,
        longitude=-77.0474,
        position_source=POSITION_SOURCE_EVENT,
    )
    assert incident_id is not None

    await service.record(
        incident_id,
        occurred_at=OCCURRED_AT + timedelta(minutes=1),
        position_source=POSITION_SOURCE_UNKNOWN,
    )

    async with database.session() as session:
        context = CoeContext.of(session)
        incident = await context.incidents.get_by_id(incident_id)

    assert incident is not None
    assert incident.latitude == -12.09066
    assert incident.longitude == -77.0474
