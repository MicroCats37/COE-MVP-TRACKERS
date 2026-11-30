"""The seed of the context of the COE.

The seed writes the twelve trackers of the fleet, the twelve brigadistas
that carry them and the assignment between the two. The tests prove that it
can be run again without leaving a duplicate behind, that the identity of a
tracker is unique, that the inactive trackers are left out of the active
fleet and that the assignment of a tracker is found from both of its sides.

The fences of the tests come from the **real** file of the deployment when it
is there, and from a small document of the test when it is not.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database import (
    AssignmentRepository,
    CoeContext,
    GeofenceRepository,
    PersonRepository,
    TrackerRepository,
)
from app.adapters.database.kmz import GeofenceImport, import_geofences
from app.adapters.database.seed import SEED_PEOPLE, SEED_TRACKERS, seed_context
from app.errors import ConflictError

SERVICE_ROOT = Path(__file__).resolve().parent.parent
REAL_KMZ = SERVICE_ROOT.parent / "backend" / "Quebradas Chosica.kmz"

needs_the_real_file = pytest.mark.skipif(
    not REAL_KMZ.is_file(),
    reason="The KMZ of the deployment is not in the repository.",
)

A_POLYGON = {
    "type": "Polygon",
    "coordinates": [[[-76.9, -12.0], [-76.8, -12.0], [-76.8, -11.9], [-76.9, -12.0]]],
}


def _fences_of_the_file() -> GeofenceImport:
    """The fences of the real file, or a small document when it is not there."""
    if REAL_KMZ.is_file():
        return import_geofences(REAL_KMZ)
    return GeofenceImport(
        geofences=(),
        unusable=(),
        source="the document of the test",
    )


async def test_the_seed_writes_the_twelve_trackers_of_the_fleet(
    session: AsyncSession,
) -> None:
    """The seed writes the trackers that the deployment of the COE reports."""
    context = CoeContext.of(session)

    await seed_context(session, imported=_fences_of_the_file())

    trackers = await context.trackers.list_all()
    assert len(trackers) == 12
    assert [tracker.dev_eui for tracker in trackers] == [
        "2CF7F1C0825001C3",
        "2CF7F1C08250024F",
        "2CF7F1C082500214",
        "2CF7F1C08250024C",
        "2CF7F1C08250020E",
        "2CF7F1C082500190",
        "2CF7F1C0825001E1",
        "2CF7F1C08250026A",
        "2CF7F1C08250023E",
        "2CF7F1C0825001C9",
        "2CF7F1C08250022A",
        "2CF7F1C082500202",
    ]
    assert trackers[0].name == "COE T-1000 A (1)"
    assert trackers[11].name == "COE T-1000 A (12)"


async def test_the_seed_writes_the_twelve_brigadistas(session: AsyncSession) -> None:
    """Every person of the roster carries the phone, the quebrada and the margin."""
    context = CoeContext.of(session)

    await seed_context(session, imported=_fences_of_the_file())

    people = await context.people.list_all()
    assert len(people) == 12
    assert people[0].full_name == "Olga Lidia Huaringa Luyo"
    assert people[0].phone == "959133726"
    assert people[0].quebrada == "Santo Domingo"
    assert people[0].margin == "Derecha"
    assert people[5].full_name == "Monica Caballero"
    assert people[5].phone == "933946378"
    assert people[5].quebrada == "Corrales"
    assert people[5].margin == "Izquierda"
    assert people[11].full_name == "Friola Silva Palma"
    assert people[11].quebrada == "Chacrasana"


async def test_the_seed_is_idempotent(session: AsyncSession) -> None:
    """The seed can be run again without writing the same record twice."""
    context = CoeContext.of(session)
    imported = _fences_of_the_file()

    first = await seed_context(session, imported=imported)
    second = await seed_context(session, imported=imported)

    assert first.trackers_created == 12
    assert first.people_created == 12
    assert first.assignments_created == 12
    assert second.trackers_created == 0
    assert second.trackers_updated == 12
    assert second.people_created == 0
    assert second.people_updated == 12
    assert second.assignments_created == 0

    assert len(await context.trackers.list_all()) == 12
    assert len(await context.people.list_all()) == 12
    assert len(await context.assignments.list_all()) == 12


async def test_the_seed_does_not_duplicate_the_geofences(session: AsyncSession) -> None:
    """The fences of the file are written once per name."""
    context = CoeContext.of(session)
    imported = _fences_of_the_file()

    first = await seed_context(session, imported=imported)
    second = await seed_context(session, imported=imported)

    assert first.geofences_created == len(imported.geofences)
    assert second.geofences_created == 0
    assert second.geofences_updated == len(imported.geofences)
    assert len(await context.geofences.list_all()) == len(imported.geofences)


@needs_the_real_file
async def test_the_fences_of_the_real_file_are_written_with_their_geometry(
    session: AsyncSession,
) -> None:
    """The perimeter of the file is the geometry that the registry keeps."""
    context = CoeContext.of(session)
    imported = import_geofences(REAL_KMZ)

    await seed_context(session, imported=imported)

    fences = {fence.name: fence for fence in await context.geofences.list_all()}
    assert len(fences) == 22
    perimeter = fences["Chacrasana"]
    assert perimeter.geometry["type"] == "Polygon"
    assert len(perimeter.geometry["coordinates"][0]) == 107


@needs_the_real_file
async def test_the_quebrada_of_a_person_is_linked_to_the_fence_of_the_file(
    session: AsyncSession,
) -> None:
    """The quebrada of the roster finds the fence of the file of the deployment."""
    context = CoeContext.of(session)

    await seed_context(session, imported=import_geofences(REAL_KMZ))

    fences = {fence.name: fence for fence in await context.geofences.list_all()}
    people = {person.phone: person for person in await context.people.list_all()}

    assert fences["Chacrasana"].id == people["930469381"].geofence_id
    assert fences["Pedregal"].id == people["997412799"].geofence_id
    assert fences["LIbertad"].id == people["914014208"].geofence_id
    assert fences["Q. Santo Domingo"].id == people["959133726"].geofence_id


async def test_the_identity_of_a_tracker_is_unique(session: AsyncSession) -> None:
    """A tracker that is already there is not written a second time."""
    trackers = TrackerRepository(session)
    context = CoeContext.of(session)

    await seed_context(session, imported=_fences_of_the_file())

    assert len(await trackers.list_all()) == 12
    with pytest.raises(ConflictError):
        await context.trackers.create(SEED_TRACKERS[0].dev_eui, name="A copy")

    assert len(await trackers.list_all()) == 12


async def test_the_inactive_trackers_are_left_out_of_the_active_fleet(
    session: AsyncSession,
) -> None:
    """An inactive tracker is kept in the registry and not in the active fleet."""
    trackers = TrackerRepository(session)
    context = CoeContext.of(session)
    await seed_context(session, imported=_fences_of_the_file())

    closed = await trackers.get_by_dev_eui(SEED_TRACKERS[0].dev_eui)
    assert closed is not None
    await trackers.set_active(closed.id, False)

    active = await trackers.list_active()
    all_of_them = await trackers.list_all()

    assert len(all_of_them) == 12
    assert len(active) == 11
    assert SEED_TRACKERS[0].dev_eui not in [tracker.dev_eui for tracker in active]
    assert closed.is_active is False
    assert len(await context.trackers.list_all()) == 12


async def test_the_assignment_of_a_tracker_is_found_from_both_sides(
    session: AsyncSession,
) -> None:
    """The assignment of a tracker is the assignment of the person."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    await seed_context(session, imported=_fences_of_the_file())

    tracker = await trackers.get_by_dev_eui(SEED_TRACKERS[0].dev_eui)
    person = await people.find_by_phone("959133726")
    assert tracker is not None
    assert person is not None

    for_the_tracker = await assignments.current_for_tracker(tracker.id)
    for_the_person = await assignments.current_for_person(person.id)

    assert len(for_the_tracker) == 1
    assert len(for_the_person) == 1
    assert for_the_tracker[0].id == for_the_person[0].id
    assert for_the_tracker[0].person_id == person.id
    assert for_the_tracker[0].role == "brigadista"


async def test_the_seed_pairs_every_tracker_with_its_person(session: AsyncSession) -> None:
    """The numbering of the seed pairs the twelve trackers with the twelve people."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    await seed_context(session, imported=_fences_of_the_file())

    for item in SEED_PEOPLE:
        tracker = await trackers.get_by_dev_eui(SEED_TRACKERS[item.number - 1].dev_eui)
        person = await people.find_by_phone(item.phone)
        assert tracker is not None
        assert person is not None
        open_ones = await assignments.current_for_tracker(tracker.id)
        assert len(open_ones) == 1
        assert open_ones[0].person_id == person.id


async def test_the_seed_leaves_the_assignment_that_another_person_holds(
    session: AsyncSession,
) -> None:
    """The seed writes the records it owns and leaves the others alone."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    await seed_context(session, imported=_fences_of_the_file())

    tracker = await trackers.get_by_dev_eui(SEED_TRACKERS[0].dev_eui)
    another = await people.create("Another person of the COE", phone="900000000")
    assert tracker is not None
    await assignments.assign(tracker.id, another.id, role="brigadista")

    result = await seed_context(session, imported=_fences_of_the_file())

    open_ones = await assignments.current_for_tracker(tracker.id)
    assert len(open_ones) == 2
    assert result.assignments_created == 0
    assert len(await assignments.list_all()) == 13


async def test_a_geofence_is_found_by_the_name_it_carries(session: AsyncSession) -> None:
    """The name of a fence is its identity, and the seed writes it once."""
    geofences = GeofenceRepository(session)
    await seed_context(session, imported=_fences_of_the_file())

    written = await geofences.create("A perimeter", A_POLYGON)

    found = await geofences.get_by_name("A perimeter")
    assert found is not None
    assert found.id == written.id
    assert found.geometry == A_POLYGON
