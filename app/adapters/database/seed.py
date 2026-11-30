"""The seed of the context of the COE and the command that writes it.

The seed writes the **twelve trackers** of the fleet of the COE, the **twelve
brigadistas** that carry them and the **assignment** between the two. The
perimeters of the quebradas come from the file of the deployment: the
importer of the KMZ reads them and the seed writes them as geofences.

The seed is **idempotent**: it writes what is missing, it refreshes what it
owns and it never writes the same record twice, so it can be run again after
a change of the file without leaving a duplicate behind.

The numbering that pairs a tracker with a brigadista is **provisional**: it
comes from the order the deployment reported the trackers in, and it is not
an identity of the fleet. Nothing but the seed uses it, and the service
offers no way to reassign a tracker yet.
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


@dataclass(frozen=True)
class SeedTracker:
    """A tracker of the fleet of the COE."""

    dev_eui: str
    name: str


@dataclass(frozen=True)
class SeedPerson:
    """A brigadista of the COE and the tracker that it carries.

    The `number` is the **provisional** pairing with the tracker of the same
    position in `SEED_TRACKERS`: the deployment reported the trackers in that
    order and the people in the order of the roster, and nothing else says
    which person carries which tracker.
    """

    number: int
    full_name: str
    phone: str
    quebrada: str
    margin: str


# The trackers of the fleet. The identities are the ones the deployment of the
# COE reports, and the names are the ones it publishes.
SEED_TRACKERS: tuple[SeedTracker, ...] = (
    SeedTracker(dev_eui="2cf7f1c0825001c3", name="COE T-1000 A (1)"),
    SeedTracker(dev_eui="2cf7f1c08250024f", name="COE T-1000 A (2)"),
    SeedTracker(dev_eui="2cf7f1c082500214", name="COE T-1000 A (3)"),
    SeedTracker(dev_eui="2cf7f1c08250024c", name="COE T-1000 A (4)"),
    SeedTracker(dev_eui="2cf7f1c08250020e", name="COE T-1000 A (5)"),
    SeedTracker(dev_eui="2cf7f1c082500190", name="COE T-1000 A (6)"),
    SeedTracker(dev_eui="2cf7f1c0825001e1", name="COE T-1000 A (7)"),
    SeedTracker(dev_eui="2cf7f1c08250026a", name="COE T-1000 A (8)"),
    SeedTracker(dev_eui="2cf7f1c08250023e", name="COE T-1000 A (9)"),
    SeedTracker(dev_eui="2cf7f1c0825001c9", name="COE T-1000 A (10)"),
    SeedTracker(dev_eui="2cf7f1c08250022a", name="COE T-1000 A (11)"),
    SeedTracker(dev_eui="2cf7f1c082500202", name="COE T-1000 A (12)"),
)

# The brigadistas of the COE, with the phone that reaches them, the quebrada
# they watch and the margin of that quebrada — the *derecha* or the
# *izquierda* of it.
SEED_PEOPLE: tuple[SeedPerson, ...] = (
    SeedPerson(1, "Olga Lidia Huaringa Luyo", "959133726", "Santo Domingo", "Derecha"),
    SeedPerson(2, "Victor Ticlla", "959437085", "Mariscal Castilla", "Derecha"),
    SeedPerson(3, "Raúl Flores Canales", "931760090", "Señor de los Milagros", "Derecha"),
    SeedPerson(4, "Carmen Morales Armas", "978331493", "La Ronda", "Derecha"),
    SeedPerson(5, "Olga Eugenio Vega", "921905321", "California", "Derecha"),
    SeedPerson(6, "Monica Caballero", "933946378", "Corrales", "Izquierda"),
    SeedPerson(7, "Deborah Juana Rodriguez Garay", "990402542", "Carossio", "Izquierda"),
    SeedPerson(8, "Jesus Reaño Del Carpio", "914014208", "La Libertad", "Izquierda"),
    SeedPerson(9, "Ana Maria Lizarraga", "997412799", "San Antonio de Pedregal", "Izquierda"),
    SeedPerson(10, "Hilda Elena Segura Churi", "986450364", "Quirio", "Izquierda"),
    SeedPerson(11, "Cristobal Milla Bautista", "942137263", "Yanacoto", "Izquierda"),
    SeedPerson(12, "Friola Silva Palma", "930469381", "Chacrasana", "Izquierda"),
)


@dataclass(frozen=True)
class SeedResult:
    """What the seed wrote, and what it could not resolve."""

    trackers_created: int = 0
    trackers_updated: int = 0
    people_created: int = 0
    people_updated: int = 0
    assignments_created: int = 0
    geofences_created: int = 0
    geofences_updated: int = 0
    unmatched_quebradas: tuple[str, ...] = ()
    ambiguous_quebradas: tuple[str, ...] = ()


async def seed_context(
    session: AsyncSession,
    *,
    imported: GeofenceImport | None = None,
) -> SeedResult:
    """Writes the context of the COE, again and again with the same result.

    The geofences come from the `imported` fences when they are given; a seed
    without a file writes the trackers, the people and the assignments and
    leaves the geofences alone.
    """
    context = CoeContext.of(session)

    fences, geofences_created, geofences_updated = await _seed_geofences(
        context.geofences, imported
    )
    trackers, trackers_created, trackers_updated = await _seed_trackers(context.trackers)
    people, people_created, people_updated, unmatched, ambiguous = await _seed_people(
        context.people, fences
    )
    assignments_created = await _seed_assignments(context.assignments, trackers, people)

    return SeedResult(
        trackers_created=trackers_created,
        trackers_updated=trackers_updated,
        people_created=people_created,
        people_updated=people_updated,
        assignments_created=assignments_created,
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
        trackers[item.dev_eui] = tracker
    return trackers, created, updated


async def _seed_people(
    repository: Any,
    fences: Mapping[str, Any],
) -> tuple[dict[str, Any], int, int, tuple[str, ...], tuple[str, ...]]:
    """Writes the twelve brigadistas, once per phone."""
    people: dict[str, Any] = {}
    created = 0
    updated = 0
    unmatched: list[str] = []
    ambiguous: list[str] = []

    for item in SEED_PEOPLE:
        fence, status = _fence_of(fences, item.quebrada)
        if status == "unmatched":
            unmatched.append(item.quebrada)
        elif status == "ambiguous":
            ambiguous.append(item.quebrada)
        geofence_id = fence.id if fence is not None else None

        existing = await repository.find_by_phone(item.phone)
        if existing is None:
            person = await repository.create(
                item.full_name,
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
                phone=item.phone,
                quebrada=item.quebrada,
                margin=item.margin,
                geofence_id=geofence_id,
            )
            updated += 1
        people[item.phone] = person
    return people, created, updated, tuple(unmatched), tuple(ambiguous)


async def _seed_assignments(
    repository: Any,
    trackers: Mapping[str, Any],
    people: Mapping[str, Any],
) -> int:
    """Opens the assignment of every tracker of the seed.

    The seed opens the assignment of the pair it owns and it opens it once:
    an assignment that is already open is left as it is. An assignment that
    the seed does not own — a second person that carries a tracker, put there
    by an operator — is **not** closed by the seed: the seed writes the
    records it owns and it leaves the others alone.
    """
    created = 0

    for item in SEED_PEOPLE:
        tracker = trackers[_dev_eui_of(item)]
        person = people[item.phone]
        open_ones = await repository.current_for_tracker(tracker.id)
        if any(assignment.person_id == person.id for assignment in open_ones):
            continue
        await repository.assign(tracker.id, person.id, role=SEED_ROLE)
        created += 1
    return created


def _dev_eui_of(person: SeedPerson) -> str:
    """The identity of the tracker that a brigadista carries."""
    return SEED_TRACKERS[person.number - 1].dev_eui


def _fence_of(fences: Mapping[str, Any], quebrada: str) -> tuple[Any | None, str]:
    """The fence of a quebrada and the way it was found.

    The names of the file of the deployment and the names of the COE do not
    always agree: the file writes `Q. Santo Domingo`, `LIbertad` and
    `Pedregal` where the roster writes `Santo Domingo`, `La Libertad` and
    `San Antonio de Pedregal`. The rule is the one that survives that
    difference: two names match when one of them holds the other, word by
    word, once the accents and the punctuation are gone. A quebrada that
    matches no fence is left without one, and a quebrada that matches two is
    left without one too: a guess is worse than an absence.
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
    """
    decomposed = unicodedata.normalize("NFKD", name)
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    words = re.sub(r"[^a-z0-9]+", " ", plain.lower()).split()
    if words and words[0] == "q":
        words = words[1:]
    return " ".join(words)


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
    arguments = parser.parse_args(argv)

    settings = get_settings()
    source = arguments.kmz if arguments.kmz is not None else settings.geofence_kmz_path
    if source is None:
        print(
            "The file of the deployment is unknown: give it with --kmz or with GEOFENCE_KMZ_PATH."
        )
        return 2

    try:
        imported = import_geofences(source)
    except KmzImportError as error:
        print(f"The file {source} could not be read: {error}")
        return 2

    result = asyncio.run(_seed(settings, imported))
    _report(settings, source, imported, result)
    return 0


async def _seed(settings: Settings, imported: GeofenceImport) -> SeedResult:
    """Opens the database of the context, writes the seed and closes it."""
    database = Database(settings.database_url.get_secret_value())
    try:
        await database.create_schema()
        async with database.session() as session:
            return await seed_context(session, imported=imported)
    finally:
        await database.dispose()


def _report(
    settings: Settings,
    source: Path,
    imported: GeofenceImport,
    result: SeedResult,
) -> None:
    """Prints what the seed wrote and what the file held that it could not use."""
    print("The seed of the context of the COE")
    print(f"  database: {describe_url(settings.database_url.get_secret_value())}")
    print(f"  file:     {source}")

    print("Trackers")
    print(f"  created {result.trackers_created}, updated {result.trackers_updated}")
    print("People")
    print(f"  created {result.people_created}, updated {result.people_updated}")
    print("Assignments")
    print(f"  created {result.assignments_created}")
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

    if imported.unusable:
        print(f"The geometries of the file that cannot be a fence: {len(imported.unusable)}")
        counts: dict[str, int] = {}
        for item in imported.unusable:
            counts[item.kind] = counts.get(item.kind, 0) + 1
        for kind in sorted(counts):
            print(f"  {kind}: {counts[kind]}")


if __name__ == "__main__":
    raise SystemExit(main())
