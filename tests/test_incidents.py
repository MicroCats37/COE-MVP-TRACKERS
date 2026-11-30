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
- the incident **carries** its alerts: the evidence travels with the fact.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.database import CoeContext, Database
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


def _evidence(alert_id: int, occurred_at: datetime) -> dict[str, object]:
    """The evidence of a report, as the incident carries it."""
    return {
        "id": alert_id,
        "devEui": IDENTITY,
        "eventType": "sos",
        "severity": "critical",
        "message": "SOS event.",
        "occurredAt": occurred_at.isoformat().replace("+00:00", "Z"),
        "latitude": -12.09066,
        "longitude": -77.0474,
        "geofenceId": None,
    }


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
    occurred_at: datetime,
    alert_id: int,
    *,
    tracker: int,
    event_type: str = "sos",
) -> RegisteredIncident:
    """Registers a report of the tracker."""
    return await service.register(
        dev_eui=IDENTITY,
        event_type=event_type,
        occurred_at=occurred_at,
        alert=_evidence(alert_id, occurred_at),
        tracker_id=tracker,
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

    registered = await _register(service, OCCURRED_AT, 1, tracker=tracker_id)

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

    registered = await _register(service, OCCURRED_AT, 1, tracker=tracker_id)

    assert len(registered.alerts) == 1
    assert registered.alerts[0]["id"] == 1
    assert registered.alerts[0]["eventType"] == "sos"


async def test_the_reports_inside_the_window_are_the_same_incident(
    database: Database,
    tracker_id: int,
) -> None:
    """Three reports of the same alarm are one incident and not three."""
    service = _service(database)

    first = await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    second = await _register(service, OCCURRED_AT + timedelta(minutes=1), 2, tracker=tracker_id)
    third = await _register(service, OCCURRED_AT + timedelta(minutes=2), 3, tracker=tracker_id)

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

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    await _register(service, OCCURRED_AT + timedelta(minutes=1), 2, tracker=tracker_id)
    confirmed = await _register(
        service,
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

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    second = await _register(
        service,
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

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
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

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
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

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    await service.close_without_report(dev_eui=IDENTITY, reported_types=frozenset())
    resumed = await _register(
        service,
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

    first = await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    late = await _register(
        service,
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

    first = await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    other = await service.register(
        dev_eui="AABBCCDDEEFF0022",
        event_type="sos",
        occurred_at=OCCURRED_AT,
        alert=_evidence(2, OCCURRED_AT),
    )

    assert other.opened is True
    assert other.incident.id != first.incident.id


async def test_two_kinds_of_event_have_two_incidents(
    database: Database,
    tracker_id: int,
) -> None:
    """The SOS of a tracker and its shock are two facts."""
    service = _service(database)

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    shock = await service.register(
        dev_eui=IDENTITY,
        event_type="shock",
        occurred_at=OCCURRED_AT,
        alert=_evidence(2, OCCURRED_AT),
    )

    assert shock.opened is True


async def test_the_incident_is_closed_when_its_reports_stop(
    database: Database,
    tracker_id: int,
) -> None:
    """An incident that is not reported any more is over."""
    service = _service(database)

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    closed = await service.close_stale(now=OCCURRED_AT + timedelta(hours=1))

    assert len(closed) == 1
    assert closed[0].incident.closed_at is not None


async def test_an_incident_that_is_reported_is_not_closed(
    database: Database,
    tracker_id: int,
) -> None:
    """A report that arrived recently keeps the incident alive."""
    service = _service(database)

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    closed = await service.close_stale(now=OCCURRED_AT + timedelta(minutes=1))

    assert closed == []


async def test_the_incident_carries_the_position_of_the_last_report(
    database: Database,
    tracker_id: int,
) -> None:
    """The position of the incident is where the subject is now."""
    service = _service(database)

    await _register(service, OCCURRED_AT, 1, tracker=tracker_id)
    await service.register(
        dev_eui=IDENTITY,
        event_type="sos",
        occurred_at=OCCURRED_AT + timedelta(minutes=1),
        alert=_evidence(2, OCCURRED_AT + timedelta(minutes=1)),
        latitude=-12.0,
        longitude=-77.0,
    )

    async with database.session() as session:
        context = CoeContext.of(session)
        incident = await context.incidents.find_open(IDENTITY, "sos")

    assert incident is not None
    assert incident.latitude == -12.0
    assert incident.longitude == -77.0


async def test_an_incident_refuses_half_a_position(
    database: Database,
    tracker_id: int,
) -> None:
    """Half a position is refused before the write."""
    service = _service(database)

    with pytest.raises(InvalidRequestError):
        await service.register(
            dev_eui=IDENTITY,
            event_type="sos",
            occurred_at=OCCURRED_AT,
            alert=_evidence(1, OCCURRED_AT),
            latitude=-12.09066,
            longitude=None,
        )
