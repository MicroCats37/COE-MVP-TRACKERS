"""The seed of the context of the COE.

The seed writes the twelve trackers of the fleet, the twelve brigadistas
that carry them and the assignment between the two. The tests prove that it
can be run again without leaving a duplicate behind, that the identity of a
tracker is unique, that the inactive trackers are left out of the active
fleet and that the assignment of a tracker is found from both of its sides.

The seed also **takes over** the records of the deployment: the roster of
the COE is written over the twelve people that the database already holds,
and the tests prove that it writes them in place — it never writes a
thirteenth person — and that it leaves one open assignment on every tracker
of the fleet.

The fences of the tests come from the **real** file of the deployment when it
is there, and from a small document of the test when it is not.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database import (
    AssignmentRepository,
    CoeContext,
    Database,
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

# The roster of the COE: the tracker that every person carries, the quebrada
# that they watch, their name and the DNI that identifies them. It is the
# roster that the deployment reported, written down here so that the tests
# do not read the roster from the code that writes it.
THE_ROSTER: tuple[tuple[str, str, str, str], ...] = (
    ("190", "Señor de los Milagros", "Veronica Soledad Villagaray Rojas", "80285189"),
    ("24F", "La Ronda", "Carmen Morales Armas", "07655877"),
    ("23E", "California", "Olga Eugenio Vega", "25700383"),
    ("20E", "Corrales", "Amelia Monica Caballero Zegrarra", "10170330"),
    ("1E1", "Carossio", "Deborah Juana Rodriguez Garay", "16168665"),
    ("26A", "La Libertad", "Iris Jesús Aponte Diaz", "09371194"),
    ("24C", "San Antonio de Pedregal", "Isabel Lucia Fernandez", "07661111"),
    ("22A", "Quirio", "Hilda Elena Segura Churi", "07687272"),
    ("214", "Yanacoto", "Bautista Cristobal Milla Vega", "10192569"),
    ("202", "Chacrasana", "Friola Silva Palma", "40808423"),
    ("1C3", "Vallecito Vizcachera", "Cathy Huaytalla Rosales", "20721401"),
    ("1C9", "Santo Domingo", "Villanueva Villar Miranda", "07680944"),
)

# The roster that the deployment of the COE holds: the twelve people that
# the seed of the previous version wrote, with the phone that reached them
# and the quebrada that they watched. It is the database that the new roster
# is written over.
THE_ROSTER_OF_THE_DEPLOYMENT: tuple[tuple[str, str, str, str], ...] = (
    ("Olga Lidia Huaringa Luyo", "959133726", "Santo Domingo", "Derecha"),
    ("Victor Ticlla", "959437085", "Mariscal Castilla", "Derecha"),
    ("Raúl Flores Canales", "931760090", "Señor de los Milagros", "Derecha"),
    ("Carmen Morales Armas", "978331493", "La Ronda", "Derecha"),
    ("Olga Eugenio Vega", "921905321", "California", "Derecha"),
    ("Monica Caballero", "933946378", "Corrales", "Izquierda"),
    ("Deborah Juana Rodriguez Garay", "990402542", "Carossio", "Izquierda"),
    ("Jesus Reaño Del Carpio", "914014208", "La Libertad", "Izquierda"),
    ("Ana Maria Lizarraga", "997412799", "San Antonio de Pedregal", "Izquierda"),
    ("Hilda Elena Segura Churi", "986450364", "Quirio", "Izquierda"),
    ("Cristobal Milla Bautista", "942137263", "Yanacoto", "Izquierda"),
    ("Friola Silva Palma", "930469381", "Chacrasana", "Izquierda"),
)

# The table of the people before it gained the DNI: the deployment wrote it
# with these columns and without that one.
OLD_PEOPLE = """
CREATE TABLE people (
    id INTEGER NOT NULL PRIMARY KEY,
    full_name VARCHAR(160) NOT NULL,
    email VARCHAR(160),
    phone VARCHAR(40) UNIQUE,
    quebrada VARCHAR(120),
    margin VARCHAR(40),
    geofence_id INTEGER REFERENCES geofences(id) ON DELETE SET NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
)
"""


def _fences_of_the_file() -> GeofenceImport:
    """The fences of the real file, or a small document when it is not there."""
    if REAL_KMZ.is_file():
        return import_geofences(REAL_KMZ)
    return GeofenceImport(
        geofences=(),
        unusable=(),
        source="the document of the test",
    )


@pytest.fixture
async def the_database_of_the_deployment(tmp_path: Path) -> Database:
    """The context of the deployment: the twelve records of the old roster.

    The table of the people is the one of the previous version — without the
    DNI — so the evolution of the schema and the takeover of the records are
    exercised the way the deployment exercises them: the people are written
    by the number of the record and the trackers are paired with them by
    their position, which is what the seed of the previous version did.
    """
    database = Database.for_path(tmp_path / "deployment.sqlite3")
    async with database.engine.begin() as connection:
        await connection.execute(text(OLD_PEOPLE))
    await database.create_schema()

    async with database.session() as session:
        context = CoeContext.of(session)
        trackers = [
            await context.trackers.create(item.dev_eui, name=item.name) for item in SEED_TRACKERS
        ]
        for index, (full_name, phone, quebrada, margin) in enumerate(THE_ROSTER_OF_THE_DEPLOYMENT):
            person = await context.people.create(
                full_name,
                dni=f"PENDING-{index + 1}",
                phone=phone,
                quebrada=quebrada,
                margin=margin,
            )
            await context.assignments.assign(trackers[index].id, person.id, role="brigadista")

    yield database
    await database.dispose()


async def test_the_roster_of_the_seed_is_the_roster_of_the_coe() -> None:
    """The roster of the seed says exactly what the deployment reported."""
    assert len(SEED_PEOPLE) == len(THE_ROSTER)
    for number, (item, expected) in enumerate(zip(SEED_PEOPLE, THE_ROSTER, strict=True), start=1):
        suffix, quebrada, full_name, dni = expected
        assert item.number == number
        assert item.tracker_suffix == suffix
        assert item.quebrada == quebrada
        assert item.full_name == full_name
        assert item.dni == dni


async def test_the_roster_names_a_tracker_of_the_fleet_and_nobody_twice() -> None:
    """Every person of the roster names a tracker of the fleet, once."""
    suffixes = [item.tracker_suffix for item in SEED_PEOPLE]
    dnis = [item.dni for item in SEED_PEOPLE]
    handles = [item.previous_phone for item in SEED_PEOPLE]

    assert sorted(suffixes) == sorted(item.suffix for item in SEED_TRACKERS)
    assert len(set(dnis)) == len(dnis)
    assert len(set(handles)) == len(handles)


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
    """Every person of the roster carries the DNI, the quebrada and the margin."""
    context = CoeContext.of(session)

    await seed_context(session, imported=_fences_of_the_file())

    people = await context.people.list_all()
    assert len(people) == 12
    assert people[0].full_name == "Veronica Soledad Villagaray Rojas"
    assert people[0].dni == "80285189"
    assert people[0].quebrada == "Señor de los Milagros"
    assert people[0].margin == "Derecha"
    assert people[3].full_name == "Amelia Monica Caballero Zegrarra"
    assert people[3].dni == "10170330"
    assert people[3].quebrada == "Corrales"
    assert people[3].margin == "Izquierda"
    assert people[11].full_name == "Villanueva Villar Miranda"
    assert people[11].dni == "07680944"
    assert people[11].quebrada == "Santo Domingo"


async def test_the_seed_pairs_every_person_with_the_tracker_of_the_roster(
    session: AsyncSession,
) -> None:
    """The tracker of every person is the one that the roster names."""
    context = CoeContext.of(session)

    await seed_context(session, imported=_fences_of_the_file())

    trackers = {tracker.dev_eui[-3:]: tracker for tracker in await context.trackers.list_all()}

    for item in SEED_PEOPLE:
        person = await context.people.find_by_dni(item.dni)
        assert person is not None
        tracker = trackers[item.tracker_suffix]
        open_ones = await context.assignments.current_for_tracker(tracker.id)
        assert len(open_ones) == 1
        assert open_ones[0].person_id == person.id
        assert open_ones[0].role == "brigadista"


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
    assert second.assignments_closed == 0

    assert len(await context.trackers.list_all()) == 12
    assert len(await context.people.list_all()) == 12
    assert len(await context.assignments.list_all()) == 12


async def test_the_seed_does_not_create_anything_when_the_database_is_already_seeded(
    session: AsyncSession,
) -> None:
    """A database that holds the roster does not receive a record more."""
    context = CoeContext.of(session)
    imported = _fences_of_the_file()

    await seed_context(session, imported=imported)
    result = await seed_context(session, imported=imported)

    assert result.trackers_created == 0
    assert result.people_created == 0
    assert result.assignments_created == 0
    assert len(await context.trackers.list_all()) == 12
    assert len(await context.people.list_all()) == 12


async def test_the_seed_takes_over_the_records_of_the_deployment(
    the_database_of_the_deployment: Database,
) -> None:
    """The roster is written over the twelve records of the deployment."""
    database = the_database_of_the_deployment

    async with database.session() as session:
        context = CoeContext.of(session)
        before = {person.id: person.phone for person in await context.people.list_all()}
        assert len(before) == 12

        result = await seed_context(session, update_only=True)

        people = await context.people.list_all()
        assert result.people_created == 0
        assert result.trackers_created == 0
        assert result.geofences_created == 0
        assert len(people) == 12

        # The records keep their identity: the same twelve of them, with the
        # same identifier, and they carry the roster of the COE.
        assert {person.id for person in people} == set(before)
        for item in SEED_PEOPLE:
            person = await context.people.find_by_dni(item.dni)
            assert person is not None
            assert person.full_name == item.full_name
            assert person.quebrada == item.quebrada
            assert person.margin == item.margin
            assert person.id == _record_of_the_deployment(before, item.previous_phone)


async def test_the_seed_reassigns_the_trackers_without_accumulating_assignments(
    the_database_of_the_deployment: Database,
) -> None:
    """The pairing of the deployment is replaced by the one of the roster."""
    database = the_database_of_the_deployment

    async with database.session() as session:
        context = CoeContext.of(session)
        trackers = {tracker.dev_eui[-3:]: tracker for tracker in await context.trackers.list_all()}

        result = await seed_context(session, update_only=True)

        assert result.assignments_created == 9
        assert result.assignments_closed == 9

        for item in SEED_PEOPLE:
            person = await context.people.find_by_dni(item.dni)
            assert person is not None
            tracker = trackers[item.tracker_suffix]
            open_ones = await context.assignments.current_for_tracker(tracker.id)
            assert len(open_ones) == 1
            assert open_ones[0].person_id == person.id

            open_of_the_person = await context.assignments.current_for_person(person.id)
            assert len(open_of_the_person) == 1
            assert open_of_the_person[0].tracker_id == tracker.id


async def test_the_seed_does_not_accumulate_active_assignments(session: AsyncSession) -> None:
    """A seed that runs again and again leaves one person on every tracker."""
    context = CoeContext.of(session)
    imported = _fences_of_the_file()

    await seed_context(session, imported=imported)
    await seed_context(session, imported=imported)
    await seed_context(session, imported=imported)

    for tracker in await context.trackers.list_all():
        assert len(await context.assignments.current_for_tracker(tracker.id)) == 1
    for person in await context.people.list_all():
        assert len(await context.assignments.current_for_person(person.id)) == 1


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

    assert fences["Chacrasana"].id == (await _person_of(session, "40808423")).geofence_id
    assert fences["Pedregal"].id == (await _person_of(session, "07661111")).geofence_id
    assert fences["LIbertad"].id == (await _person_of(session, "09371194")).geofence_id
    assert fences["Q. Santo Domingo"].id == (await _person_of(session, "07680944")).geofence_id
    assert (
        fences["El Vallecito (La Vizcachera)"].id
        == (await _person_of(session, "20721401")).geofence_id
    )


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

    tracker = await trackers.get_by_dev_eui(SEED_TRACKERS[9].dev_eui)
    person = await people.find_by_dni("07680944")
    assert tracker is not None
    assert person is not None

    for_the_tracker = await assignments.current_for_tracker(tracker.id)
    for_the_person = await assignments.current_for_person(person.id)

    assert len(for_the_tracker) == 1
    assert len(for_the_person) == 1
    assert for_the_tracker[0].id == for_the_person[0].id
    assert for_the_tracker[0].person_id == person.id
    assert for_the_tracker[0].role == "brigadista"


async def test_the_seed_closes_the_assignment_that_the_roster_does_not_own(
    session: AsyncSession,
) -> None:
    """A tracker of the fleet carries one person: the roster says which one."""
    trackers = TrackerRepository(session)
    people = PersonRepository(session)
    assignments = AssignmentRepository(session)
    await seed_context(session, imported=_fences_of_the_file())

    tracker = await trackers.get_by_dev_eui(SEED_TRACKERS[0].dev_eui)
    another = await people.create("Another person of the COE", dni="90000000")
    assert tracker is not None
    await assignments.assign(tracker.id, another.id, role="brigadista")

    result = await seed_context(session, imported=_fences_of_the_file())

    open_ones = await assignments.current_for_tracker(tracker.id)
    assert len(open_ones) == 1
    assert open_ones[0].person_id != another.id
    assert result.assignments_created == 0
    assert result.assignments_closed == 1


async def test_a_geofence_is_found_by_the_name_it_carries(session: AsyncSession) -> None:
    """The name of a fence is its identity, and the seed writes it once."""
    geofences = GeofenceRepository(session)
    await seed_context(session, imported=_fences_of_the_file())

    written = await geofences.create("A perimeter", A_POLYGON)

    found = await geofences.get_by_name("A perimeter")
    assert found is not None
    assert found.id == written.id
    assert found.geometry == A_POLYGON


async def _person_of(session: AsyncSession, dni: str) -> object:
    """The person of the roster that the DNI identifies."""
    context = CoeContext.of(session)
    person = await context.people.find_by_dni(dni)
    assert person is not None
    return person


def _record_of_the_deployment(before: dict[int, str], phone: str | None) -> int:
    """The identifier of the record of the deployment that carried the phone."""
    assert phone is not None
    found = [identifier for identifier, value in before.items() if value == phone]
    assert len(found) == 1
    return found[0]
