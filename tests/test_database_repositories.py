"""The invariants of the repositories of the context of the COE.

These tests write the context with the repositories and read it back with
them. They need no seed data: every row they need is written by the test
itself, so they describe the behavior of the repositories and not the shape
of a seed that belongs to another task.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database import (
    AlertRepository,
    AssignmentRepository,
    GeofenceRepository,
    PersonRepository,
    TrackerRepository,
    normalize_dev_eui,
    utc_now,
)
from app.errors import ConflictError, InvalidRequestError

A_POLYGON = {
    "type": "Polygon",
    "coordinates": [[[-70.6, -33.4], [-70.5, -33.4], [-70.5, -33.3], [-70.6, -33.3]]],
}


async def test_a_tracker_is_written_and_read_by_its_identity(session: AsyncSession) -> None:
    """A tracker is found by the identity it reports."""
    repository = TrackerRepository(session)

    written = await repository.create("A1B2C3D4E5F60010", name="A tracker")

    found = await repository.get_by_dev_eui("a1b2c3d4e5f60010")

    assert found is not None
    assert found.id == written.id
    assert found.name == "A tracker"


async def test_the_identity_of_a_tracker_is_normalized(session: AsyncSession) -> None:
    """The case and the separators of the identity do not make a new tracker."""
    repository = TrackerRepository(session)

    await repository.create("a1-b2-c3-d4-e5-f6-00-11")

    assert normalize_dev_eui("a1-b2-c3-d4-e5-f6-00-11") == "A1B2C3D4E5F60011"
    assert await repository.get_by_dev_eui("A1B2C3D4E5F60011") is not None


async def test_the_same_identity_is_refused(session: AsyncSession) -> None:
    """A tracker that is already there is not written twice."""
    repository = TrackerRepository(session)
    await repository.create("A1B2C3D4E5F60012")

    with pytest.raises(ConflictError):
        await repository.create("A1B2C3D4E5F60012")

    assert len(await repository.list_all()) == 1


async def test_the_inactive_trackers_are_not_part_of_the_active_fleet(
    session: AsyncSession,
) -> None:
    """An inactive tracker is kept, but it is not offered as an active one."""
    repository = TrackerRepository(session)
    active = await repository.create("A1B2C3D4E5F60013")
    inactive = await repository.create("A1B2C3D4E5F60014")
    await repository.set_active(inactive.id, False)

    active_ones = await repository.list_active()

    assert [tracker.id for tracker in active_ones] == [active.id]
    assert len(await repository.list_all()) == 2


async def test_a_tracker_is_closed_and_opened(session: AsyncSession) -> None:
    """The flag of activity follows the tracker."""
    repository = TrackerRepository(session)
    tracker = await repository.create("A1B2C3D4E5F60015")

    closed = await repository.set_active(tracker.id, False)
    assert closed is not None
    assert closed.is_active is False

    opened = await repository.set_active(tracker.id, True)
    assert opened is not None
    assert opened.is_active is True


async def test_a_person_is_written_and_read(session: AsyncSession) -> None:
    """A person is found by the email it carries."""
    repository = PersonRepository(session)

    written = await repository.create(
        "A person of the COE",
        dni="10203040",
        email="person@coe.local",
    )

    found = await repository.find_by_email("person@coe.local")

    assert found is not None
    assert found.id == written.id
    assert found.full_name == "A person of the COE"


async def test_a_person_is_found_by_the_dni_that_identifies_them(session: AsyncSession) -> None:
    """The DNI is the identity of a person of the COE."""
    repository = PersonRepository(session)

    written = await repository.create("A person of the COE", dni="07655877")

    found = await repository.find_by_dni("07655877")

    assert found is not None
    assert found.id == written.id
    assert found.dni == "07655877"


async def test_a_person_can_be_written_without_a_phone(session: AsyncSession) -> None:
    """The phone is optional: a person without one is a person."""
    repository = PersonRepository(session)

    written = await repository.create("A person of the COE", dni="10203040")

    assert written.phone is None


async def test_a_phone_that_is_absent_keeps_the_one_of_the_record(session: AsyncSession) -> None:
    """A roster without a phone leaves the phone of the record alone."""
    repository = PersonRepository(session)

    written = await repository.create(
        "A person of the COE",
        dni="10203040",
        phone="959133726",
    )

    updated = await repository.update(
        written.id,
        full_name="Another name of the same person",
        dni="10203040",
        phone=None,
        quebrada="La Ronda",
        margin="Derecha",
        geofence_id=None,
    )

    assert updated is not None
    assert updated.phone == "959133726"
    assert updated.full_name == "Another name of the same person"


async def test_an_assignment_is_found_from_both_sides(session: AsyncSession) -> None:
    """The assignment of a tracker is the assignment of the person."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    tracker = await trackers.create("A1B2C3D4E5F60016")
    person = await people.create("A person of the COE", dni="10203040")

    assignment = await assignments.assign(tracker.id, person.id, role="operator")

    for_the_tracker = await assignments.current_for_tracker(tracker.id)
    for_the_person = await assignments.current_for_person(person.id)

    assert [item.id for item in for_the_tracker] == [assignment.id]
    assert [item.id for item in for_the_person] == [assignment.id]
    assert for_the_tracker[0].role == "operator"


async def test_a_pair_that_is_already_assigned_is_refused(session: AsyncSession) -> None:
    """A tracker carries a person once at a time."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    tracker = await trackers.create("A1B2C3D4E5F60017")
    person = await people.create("A person of the COE", dni="10203041")
    tracker_id = tracker.id
    person_id = person.id
    await assignments.assign(tracker_id, person_id)

    with pytest.raises(ConflictError):
        await assignments.assign(tracker_id, person_id)

    assert len(await assignments.current_for_tracker(tracker_id)) == 1


async def test_a_closed_assignment_frees_the_pair(session: AsyncSession) -> None:
    """A closed assignment is history and not an open one."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    tracker = await trackers.create("A1B2C3D4E5F60018")
    person = await people.create("A person of the COE", dni="10203042")
    assignment = await assignments.assign(tracker.id, person.id)

    closed = await assignments.unassign(assignment.id)

    assert closed is not None
    assert closed.unassigned_at is not None
    assert await assignments.current_for_tracker(tracker.id) == []
    assert await assignments.current_for_person(person.id) == []
    assert len(await assignments.list_all()) == 1

    reopened = await assignments.assign(tracker.id, person.id)

    assert reopened.id != assignment.id
    assert len(await assignments.current_for_tracker(tracker.id)) == 1


async def test_a_geofence_keeps_its_geometry(session: AsyncSession) -> None:
    """The geometry of a geofence is the one it was written with."""
    repository = GeofenceRepository(session)

    written = await repository.create("A perimeter", A_POLYGON, description="A description")

    found = await repository.get_by_id(written.id)

    assert found is not None
    assert found.geometry == A_POLYGON
    assert found.description == "A description"


async def test_an_alert_without_a_position_says_so(session: AsyncSession) -> None:
    """An alert with no coordinates stores none."""
    repository = AlertRepository(session)

    alert = await repository.create("A1B2C3D4E5F60019", "panic")

    assert alert.latitude is None
    assert alert.longitude is None
    assert alert.dev_eui == "A1B2C3D4E5F60019"


async def test_an_alert_refuses_half_a_position(session: AsyncSession) -> None:
    """A latitude and no longitude is refused before the write."""
    repository = AlertRepository(session)

    with pytest.raises(InvalidRequestError):
        await repository.create("A1B2C3D4E5F60020", "panic", latitude=-33.4)

    assert await repository.list_recent() == []


async def test_the_alerts_are_read_from_the_most_recent(session: AsyncSession) -> None:
    """The history of the alerts is ordered by the instant of the event."""
    repository = AlertRepository(session)
    now = utc_now()

    await repository.create("A1B2C3D4E5F60021", "panic", occurred_at=now - timedelta(minutes=5))
    await repository.create("A1B2C3D4E5F60022", "exit", occurred_at=now)

    recent = await repository.list_recent()

    assert [alert.event_type for alert in recent] == ["exit", "panic"]


async def test_the_alerts_of_a_tracker_are_the_ones_of_that_tracker(
    session: AsyncSession,
) -> None:
    """The history of a tracker holds its alerts and not the ones of another."""
    trackers = TrackerRepository(session)
    alerts = AlertRepository(session)
    tracker = await trackers.create("A1B2C3D4E5F60023")
    other = await trackers.create("A1B2C3D4E5F60024")
    await alerts.create(tracker.dev_eui, "panic", tracker_id=tracker.id)
    await alerts.create(other.dev_eui, "exit", tracker_id=other.id)

    of_the_tracker = await alerts.list_for_tracker(tracker.id)

    assert len(of_the_tracker) == 1
    assert of_the_tracker[0].event_type == "panic"
