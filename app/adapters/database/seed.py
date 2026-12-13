"""The seed of the context of the COE and the command that writes it.

The seed writes the **twelve trackers** of the fleet of the COE, the **twelve
brigadistas** that carry them and the **assignment** between the two. The
perimeters of the quebradas come from the file of the deployment: the
importer of the KMZ reads them and the seed writes them as geofences.

The seed is **idempotent**: it writes what is missing, it refreshes what it
owns and it never writes the same record twice, so it can be run again after
a change of the file without leaving a duplicate behind.

The **DNI** is the identity of a person and the seed looks the brigadista up
with it. The **phone** is optional — the roster of the deployment does not
always carry one — and the seed never puts the DNI where the phone belongs.

The pairing between a brigadista and a tracker is **explicit**: the roster
names the tracker of every person with the suffix of its identity, and the
seed writes exactly that pairing. A tracker of the fleet carries **one**
person: when the roster pairs it with another one, the seed closes the
assignment that is open and opens the new one, so the seed never leaves two
people open on the same tracker.

The roster **takes over** the records of the deployment: the people of the
previous version of the roster and the people of this one are the same
twelve records, and the seed writes them in place — it never writes a
thirteenth person. The identity that finds a record is the DNI, and the
phone that the record carried is the handle that finds the ones that do not
carry the DNI yet.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database import CoeContext, Database
from app.adapters.database.engine import describe_url
from app.adapters.database.kmz import GeofenceImport, KmzImportError, import_geofences
from app.config import Settings, get_settings

__all__ = [
    "SEED_PEOPLE",
    "SEED_TRACKERS",
    "SeedPerson",
    "SeedResult",
    "SeedTracker",
    "main",
    "seed_context",
]

# The role that the seed gives to the assignment of a tracker.
SEED_ROLE = "brigadista"

# The prefix that the deployment gives to every tracker of the COE. The
# identity of a tracker is the prefix and the suffix that the roster writes:
# the suffix `190` is the tracker `2cf7f1c082500190`.
TRACKER_DEV_EUI_PREFIX = "2cf7f1c082500"

# The articles that the file of the deployment writes and that the roster
# does not: the file names `El Vallecito (La Vizcachera)` and the roster
# names `Vallecito Vizcachera`.
_ARTICLES = frozenset({"el", "la"})


@dataclass(frozen=True)
class SeedTracker:
    """A tracker of the fleet of the COE.

    The `suffix` is the last part of the identity that the deployment
    reports, and it is the way that the roster names the tracker.
    """

    suffix: str
    name: str

    @property
    def dev_eui(self) -> str:
        """The identity that the deployment reports for the tracker."""
        return f"{TRACKER_DEV_EUI_PREFIX}{self.suffix.lower()}"


@dataclass(frozen=True)
class SeedPerson:
    """A brigadista of the COE and the tracker that it carries.

    The `dni` is the identity of the person and it is **required**.

    The `phone` is **optional**: the roster of the deployment does not
    always carry one, and a person without a phone is a person and not an
    error. When the roster does not carry one, the seed leaves the phone
    that the record carries alone.

    The `previous_phone` is the handle of the **record of the deployment**
    that this person takes over: the records were written before the DNI
    existed, and the phone that they carried is what identifies them. It is
    used only to find a record that does not carry the DNI yet.
    """

    number: int
    full_name: str
    dni: str
    phone: str | None
    previous_phone: str | None
    quebrada: str
    margin: str
    tracker_suffix: str


# The trackers of the fleet. The suffix is the last part of the identity that
# the deployment reports, and the names are the ones it publishes.
SEED_TRACKERS: tuple[SeedTracker, ...] = (
    SeedTracker(suffix="1C3", name="COE T-1000 A (1)"),
    SeedTracker(suffix="24F", name="COE T-1000 A (2)"),
    SeedTracker(suffix="214", name="COE T-1000 A (3)"),
    SeedTracker(suffix="24C", name="COE T-1000 A (4)"),
    SeedTracker(suffix="20E", name="COE T-1000 A (5)"),
    SeedTracker(suffix="190", name="COE T-1000 A (6)"),
    SeedTracker(suffix="1E1", name="COE T-1000 A (7)"),
    SeedTracker(suffix="26A", name="COE T-1000 A (8)"),
    SeedTracker(suffix="23E", name="COE T-1000 A (9)"),
    SeedTracker(suffix="1C9", name="COE T-1000 A (10)"),
    SeedTracker(suffix="22A", name="COE T-1000 A (11)"),
    SeedTracker(suffix="202", name="COE T-1000 A (12)"),
)

# The brigadistas of the COE: the DNI that identifies them, the phone that
# reaches them when the roster carries one, the quebrada that they watch,
# the margin of that quebrada — the *derecha* or the *izquierda* of it — and
# the tracker that they carry.
#
# The `previous_phone` is the handle of the record of the deployment that the
# person takes over: the twelve records of the database were written before
# the DNI existed, and these are the phones that identify them. The roster
# takes the record over as it is: the record keeps its identity and its
# phone, and it receives the name, the DNI, the quebrada and the tracker of
# the roster.
SEED_PEOPLE: tuple[SeedPerson, ...] = (
    SeedPerson(
        number=1,
        full_name="Veronica Soledad Villagaray Rojas",
        dni="80285189",
        phone=None,
        previous_phone="931760090",
        quebrada="Señor de los Milagros",
        margin="Derecha",
        tracker_suffix="190",
    ),
    SeedPerson(
        number=2,
        full_name="Carmen Morales Armas",
        dni="07655877",
        phone="978331493",
        previous_phone="978331493",
        quebrada="La Ronda",
        margin="Derecha",
        tracker_suffix="24F",
    ),
    SeedPerson(
        number=3,
        full_name="Olga Eugenio Vega",
        dni="25700383",
        phone="921905321",
        previous_phone="921905321",
        quebrada="California",
        margin="Derecha",
        tracker_suffix="23E",
    ),
    SeedPerson(
        number=4,
        full_name="Amelia Monica Caballero Zegrarra",
        dni="10170330",
        phone="933946378",
        previous_phone="933946378",
        quebrada="Corrales",
        margin="Izquierda",
        tracker_suffix="20E",
    ),
    SeedPerson(
        number=5,
        full_name="Deborah Juana Rodriguez Garay",
        dni="16168665",
        phone="990402542",
        previous_phone="990402542",
        quebrada="Carossio",
        margin="Izquierda",
        tracker_suffix="1E1",
    ),
    SeedPerson(
        number=6,
        full_name="Iris Jesús Aponte Diaz",
        dni="09371194",
        phone=None,
        previous_phone="914014208",
        quebrada="La Libertad",
        margin="Izquierda",
        tracker_suffix="26A",
    ),
    SeedPerson(
        number=7,
        full_name="Isabel Lucia Fernandez",
        dni="07661111",
        phone=None,
        previous_phone="997412799",
        quebrada="San Antonio de Pedregal",
        margin="Izquierda",
        tracker_suffix="24C",
    ),
    SeedPerson(
        number=8,
        full_name="Hilda Elena Segura Churi",
        dni="07687272",
        phone="986450364",
        previous_phone="986450364",
        quebrada="Quirio",
        margin="Izquierda",
        tracker_suffix="22A",
    ),
    SeedPerson(
        number=9,
        full_name="Bautista Cristobal Milla Vega",
        dni="10192569",
        phone="942137263",
        previous_phone="942137263",
        quebrada="Yanacoto",
        margin="Izquierda",
        tracker_suffix="214",
    ),
    SeedPerson(
        number=10,
        full_name="Friola Silva Palma",
        dni="40808423",
        phone="930469381",
        previous_phone="930469381",
        quebrada="Chacrasana",
        margin="Izquierda",
        tracker_suffix="202",
    ),
    SeedPerson(
        number=11,
        full_name="Cathy Huaytalla Rosales",
        dni="20721401",
        phone=None,
        previous_phone="959437085",
        quebrada="Vallecito Vizcachera",
        margin="Derecha",
        tracker_suffix="1C3",
    ),
    SeedPerson(
        number=12,
        full_name="Villanueva Villar Miranda",
        dni="07680944",
        phone=None,
        previous_phone="959133726",
        quebrada="Santo Domingo",
        margin="Derecha",
        tracker_suffix="1C9",
    ),
)


@dataclass(frozen=True)
class SeedResult:
    """What the seed wrote, and what it could not resolve."""

    trackers_created: int = 0
    trackers_updated: int = 0
    people_created: int = 0
    people_updated: int = 0
    assignments_created: int = 0
    assignments_closed: int = 0
    geofences_created: int = 0
    geofences_updated: int = 0
    unmatched_quebradas: tuple[str, ...] = ()
    ambiguous_quebradas: tuple[str, ...] = ()


async def seed_context(
    session: AsyncSession,
    *,
    imported: GeofenceImport | None = None,
    update_only: bool = False,
) -> SeedResult:
    """Writes the context of the COE, again and again with the same result.

    The geofences come from the `imported` fences when they are given; a seed
    without a file writes the trackers, the people and the assignments and
    leaves the geofences alone. The update-only mode changes existing people
    and assignments only: it refuses a missing tracker or person before it
    writes anything, and it leaves tracker and geofence records untouched.
    """
    context = CoeContext.of(session)

    if update_only:
        fences = {fence.name: fence for fence in await context.geofences.list_all()}
        trackers = await _existing_trackers(context.trackers)
        geofences_created = geofences_updated = trackers_created = trackers_updated = 0
    else:
        fences, geofences_created, geofences_updated = await _seed_geofences(
            context.geofences, imported
        )
        trackers, trackers_created, trackers_updated = await _seed_trackers(context.trackers)
    people, people_created, people_updated, unmatched, ambiguous = await _seed_people(
        context.people, fences, update_only=update_only
    )
    assignments_created, assignments_closed = await _seed_assignments(
        context.assignments, trackers, people
    )

    return SeedResult(
        trackers_created=trackers_created,
        trackers_updated=trackers_updated,
        people_created=people_created,
        people_updated=people_updated,
        assignments_created=assignments_created,
        assignments_closed=assignments_closed,
        geofences_created=geofences_created,
        geofences_updated=geofences_updated,
        unmatched_quebradas=unmatched,
        ambiguous_quebradas=ambiguous,
    )


async def _seed_geofences(
    repository: Any,
    imported: GeofenceImport | None,
) -> tuple[dict[str, Any], int, int]:
    """Writes the fences of the file, once per name."""
    fences: dict[str, Any] = {}
    created = 0
    updated = 0
    if imported is None:
        return fences, created, updated

    description = f"Perimeter of the quebrada imported from {imported.source}."
    for item in imported.geofences:
        existing = await repository.get_by_name(item.name)
        if existing is None:
            fence = await repository.create(item.name, item.geometry, description=description)
            created += 1
        else:
            fence = await repository.update(
                existing.id,
                name=item.name,
                geometry=item.geometry,
                description=description,
            )
            updated += 1
        fences[item.name] = fence
    return fences, created, updated


async def _seed_trackers(repository: Any) -> tuple[dict[str, Any], int, int]:
    """Writes the twelve trackers of the fleet, once per identity."""
    trackers: dict[str, Any] = {}
    created = 0
    updated = 0

    for item in SEED_TRACKERS:
        existing = await repository.get_by_dev_eui(item.dev_eui)
        if existing is None:
            tracker = await repository.create(item.dev_eui, name=item.name, is_active=True)
            created += 1
        else:
            tracker = await repository.update(existing.id, name=item.name, is_active=True)
            updated += 1
        trackers[item.suffix] = tracker
    return trackers, created, updated


async def _existing_trackers(repository: Any) -> dict[str, Any]:
    """The twelve deployment trackers, or an error before any update occurs."""
    trackers: dict[str, Any] = {}
    missing: list[str] = []
    for item in SEED_TRACKERS:
        tracker = await repository.get_by_dev_eui(item.dev_eui)
        if tracker is None:
            missing.append(item.suffix)
        else:
            trackers[item.suffix] = tracker
    if missing:
        raise ValueError(
            "The update-only roster requires the existing trackers: " + ", ".join(missing)
        )
    return trackers


async def _seed_people(
    repository: Any,
    fences: Mapping[str, Any],
    *,
    update_only: bool = False,
) -> tuple[dict[str, Any], int, int, tuple[str, ...], tuple[str, ...]]:
    """Writes the twelve brigadistas, once per DNI."""
    people: dict[str, Any] = {}
    created = 0
    updated = 0
    unmatched: list[str] = []
    ambiguous: list[str] = []

    existing_by_dni = {item.dni: await _find_the_record(repository, item) for item in SEED_PEOPLE}
    if update_only:
        missing = [item.dni for item in SEED_PEOPLE if existing_by_dni[item.dni] is None]
        if missing:
            raise ValueError(
                "The update-only roster requires the existing people with DNI: "
                + ", ".join(missing)
            )

    for item in SEED_PEOPLE:
        fence, status = _fence_of(fences, item.quebrada)
        if status == "unmatched":
            unmatched.append(item.quebrada)
        elif status == "ambiguous":
            ambiguous.append(item.quebrada)
        geofence_id = fence.id if fence is not None else None

        existing = existing_by_dni[item.dni]
        if existing is None:
            person = await repository.create(
                item.full_name,
                dni=item.dni,
                phone=item.phone,
                quebrada=item.quebrada,
                margin=item.margin,
                geofence_id=geofence_id,
            )
            created += 1
        else:
            person = await repository.update(
                existing.id,
                full_name=item.full_name,
                dni=item.dni,
                phone=item.phone,
                quebrada=item.quebrada,
                margin=item.margin,
                geofence_id=geofence_id,
            )
            updated += 1
        people[item.dni] = person
    return people, created, updated, tuple(unmatched), tuple(ambiguous)


async def _find_the_record(repository: Any, item: SeedPerson) -> Any | None:
    """The record of the database that a person of the roster takes over.

    The DNI is the identity of a person, so the record that carries it is
    the one that the seed writes. The records of the deployment were written
    before the DNI existed: the phone that they carried is the handle that
    finds them, and it is used only when the DNI finds nothing yet.
    """
    found = await repository.find_by_dni(item.dni)
    if found is not None:
        return found
    if item.previous_phone is None:
        return None
    return await repository.find_by_phone(item.previous_phone)


async def _seed_assignments(
    repository: Any,
    trackers: Mapping[str, Any],
    people: Mapping[str, Any],
) -> tuple[int, int]:
    """The pairing of the fleet: one tracker, one person, one open assignment.

    The seed owns the pairing of the twelve trackers of the fleet. When the
    roster pairs a tracker with another person, the assignment that is open
    is closed and the new one is opened: a tracker of the fleet carries one
    person and never two, and the seed never leaves an assignment open that
    the roster does not say.
    """
    created = 0
    closed = 0

    for item in SEED_PEOPLE:
        tracker = trackers.get(item.tracker_suffix)
        if tracker is None:
            raise ValueError(
                f"The roster names a tracker that the fleet does not have: {item.tracker_suffix}"
            )
        person = people[item.dni]

        open_ones = await repository.current_for_tracker(tracker.id)
        mine = [assignment for assignment in open_ones if assignment.person_id == person.id]
        for assignment in open_ones:
            if assignment.person_id != person.id:
                await repository.unassign(assignment.id)
                closed += 1
        if not mine:
            await repository.assign(tracker.id, person.id, role=SEED_ROLE)
            created += 1

        # A brigadista carries one tracker: an assignment that is still open
        # on another tracker is closed.
        for assignment in await repository.current_for_person(person.id):
            if assignment.tracker_id != tracker.id:
                await repository.unassign(assignment.id)
                closed += 1
    return created, closed


def _fence_of(fences: Mapping[str, Any], quebrada: str) -> tuple[Any | None, str]:
    """The fence of a quebrada and the way it was found.

    The names of the file of the deployment and the names of the COE do not
    always agree: the file writes `Q. Santo Domingo`, `LIbertad`,
    `Pedregal` and `El Vallecito (La Vizcachera)` where the roster writes
    `Santo Domingo`, `La Libertad`, `San Antonio de Pedregal` and
    `Vallecito Vizcachera`. The rule is the one that survives that
    difference: two names match when one of them holds the other, word by
    word, once the accents, the punctuation and the articles are gone. A
    quebrada that matches no fence is left without one, and a quebrada that
    matches two is left without one too: a guess is worse than an absence.
    """
    target = _normalized(quebrada)
    matches = [fence for name, fence in fences.items() if _holds(_normalized(name), target)]
    if len(matches) == 1:
        return matches[0], "matched"
    if not matches:
        return None, "unmatched"
    return None, "ambiguous"


def _normalized(name: str) -> str:
    """A name of a quebrada or of a fence, without the noise of the writing.

    The accents are folded into their letter, the punctuation is a space and
    the leading `q` of the file — the `Q.` of `Q. Santo Domingo` — is
    dropped, because the file names the quebradas with a letter and the
    roster names them without it.

    The articles are dropped as well: the file writes `El Vallecito (La
    Vizcachera)` and the roster writes `Vallecito Vizcachera`, and the
    article of a name is not part of the name of the quebrada.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    words = re.sub(r"[^a-z0-9]+", " ", plain.lower()).split()
    if words and words[0] == "q":
        words = words[1:]
    return " ".join(word for word in words if word not in _ARTICLES)


def _holds(name: str, other: str) -> bool:
    """Whether one of the two names holds the other, word by word."""
    if not name or not other:
        return False
    if name == other:
        return True
    return f" {other} " in f" {name} " or f" {name} " in f" {other} "


def main(argv: list[str] | None = None) -> int:
    """The command that seeds the context of the COE.

    The file of the deployment is read and the context of the database is
    written. The command answers with what it wrote and with the geometries
    of the file that could not become a fence.
    """
    parser = argparse.ArgumentParser(
        prog="uv run python -m app.adapters.database.seed",
        description="Seeds the trackers, the people, the assignments and the geofences of the COE.",
    )
    parser.add_argument(
        "--kmz",
        type=Path,
        default=None,
        help="The KMZ or the KML that holds the perimeters of the quebradas.",
    )
    parser.add_argument(
        "--update-only",
        action="store_true",
        help=(
            "Updates the existing roster and assignments without creating "
            "trackers, people or geofences."
        ),
    )
    arguments = parser.parse_args(argv)

    settings = get_settings()
    source = arguments.kmz if arguments.kmz is not None else settings.geofence_kmz_path
    if source is None and not arguments.update_only:
        print(
            "The file of the deployment is unknown: give it with --kmz or with GEOFENCE_KMZ_PATH."
        )
        return 2

    imported = None
    if not arguments.update_only:
        assert source is not None
        try:
            imported = import_geofences(source)
        except KmzImportError as error:
            print(f"The file {source} could not be read: {error}")
            return 2

    result = asyncio.run(_seed(settings, imported, update_only=arguments.update_only))
    _report(settings, source, imported, result)
    return 0


async def _seed(
    settings: Settings,
    imported: GeofenceImport | None,
    *,
    update_only: bool = False,
) -> SeedResult:
    """Opens the database of the context, writes the seed and closes it."""
    database = Database(settings.database_url.get_secret_value())
    try:
        await database.create_schema()
        async with database.session() as session:
            return await seed_context(session, imported=imported, update_only=update_only)
    finally:
        await database.dispose()


def _report(
    settings: Settings,
    source: Path | None,
    imported: GeofenceImport | None,
    result: SeedResult,
) -> None:
    """Prints what the seed wrote and what the file held that it could not use."""
    print("The seed of the context of the COE")
    print(f"  database: {describe_url(settings.database_url.get_secret_value())}")
    print(f"  file:     {source if source is not None else 'existing geofences'}")

    print("Trackers")
    print(f"  created {result.trackers_created}, updated {result.trackers_updated}")
    print("People")
    print(f"  created {result.people_created}, updated {result.people_updated}")
    print("Assignments")
    print(f"  created {result.assignments_created}, closed {result.assignments_closed}")
    print("Geofences")
    print(f"  created {result.geofences_created}, updated {result.geofences_updated}")

    if result.unmatched_quebradas:
        print("The quebradas that no fence of the file holds:")
        for quebrada in result.unmatched_quebradas:
            print(f"  {quebrada}")
    if result.ambiguous_quebradas:
        print("The quebradas that more than one fence of the file holds:")
        for quebrada in result.ambiguous_quebradas:
            print(f"  {quebrada}")

    if imported is not None and imported.unusable:
        print(f"The geometries of the file that cannot be a fence: {len(imported.unusable)}")
        counts: dict[str, int] = {}
        for item in imported.unusable:
            counts[item.kind] = counts.get(item.kind, 0) + 1
        for kind in sorted(counts):
            print(f"  {kind}: {counts[kind]}")


if __name__ == "__main__":
    raise SystemExit(main())
