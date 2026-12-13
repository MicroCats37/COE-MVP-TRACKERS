"""The invariants of the tables of the context of the COE.

These tests write the tables directly, without the repositories, because the
invariants they prove belong to the **database** and not to the code that
writes it: a uniqueness that the storage refuses, a pair of coordinates that
travels together, a foreign key that is enforced.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database.models import (
    AlertEvent,
    Base,
    Geofence,
    Person,
    Tracker,
    TrackerAssignment,
    utc_now,
)

A_POLYGON = {
    "type": "Polygon",
    "coordinates": [[[-70.6, -33.4], [-70.5, -33.4], [-70.5, -33.3], [-70.6, -33.3]]],
}


async def test_the_tables_of_the_context_exist() -> None:
    """The context owns the tables the COE console reads and the receipts."""
    assert set(Base.metadata.tables) == {
        "trackers",
        "people",
        "tracker_assignments",
        "geofences",
        "alerts",
        "incidents",
        "confirmation_receipts",
    }


async def test_the_dev_eui_of_a_tracker_is_unique(session: AsyncSession) -> None:
    """Two trackers cannot carry the same identity."""
    session.add(Tracker(dev_eui="A1B2C3D4E5F60001"))
    await session.commit()

    session.add(Tracker(dev_eui="A1B2C3D4E5F60001"))

    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_a_tracker_is_active_when_it_is_written(session: AsyncSession) -> None:
    """A tracker belongs to the fleet until it is closed."""
    tracker = Tracker(dev_eui="A1B2C3D4E5F60002")
    session.add(tracker)
    await session.commit()

    assert tracker.is_active is True


async def test_the_geometry_of_a_geofence_keeps_its_shape(session: AsyncSession) -> None:
    """The GeoJSON of a geofence is stored as it was written."""
    session.add(Geofence(name="A perimeter", geometry=A_POLYGON))
    await session.commit()

    geofence = (await session.scalars(select(Geofence))).one()

    assert geofence.geometry == A_POLYGON


async def test_an_alert_refuses_half_a_position(session: AsyncSession) -> None:
    """A latitude and no longitude is not a position."""
    session.add(AlertEvent(dev_eui="A1B2C3D4E5F60003", event_type="panic", latitude=-33.4))

    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_the_foreign_keys_are_enforced(session: AsyncSession) -> None:
    """An assignment of a tracker that does not exist is refused."""
    session.add(TrackerAssignment(tracker_id=999, person_id=999))

    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_the_assignments_of_a_tracker_go_with_it(session: AsyncSession) -> None:
    """The assignments of a tracker that is removed are removed with it."""
    tracker = Tracker(dev_eui="A1B2C3D4E5F60004")
    person = Person(full_name="A person of the COE", dni="10203040")
    session.add_all([tracker, person])
    await session.commit()

    session.add(TrackerAssignment(tracker_id=tracker.id, person_id=person.id))
    await session.commit()

    await session.delete(tracker)
    await session.commit()

    assert (await session.scalars(select(TrackerAssignment))).all() == []


async def test_the_dni_of_a_person_is_required(session: AsyncSession) -> None:
    """A person without a DNI is refused: the document identifies them."""
    session.add(Person(full_name="A person of the COE", dni=None))

    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_the_dni_of_a_person_is_unique(session: AsyncSession) -> None:
    """Two people cannot carry the same DNI."""
    session.add(Person(full_name="A person of the COE", dni="07655877"))
    await session.commit()

    session.add(Person(full_name="Another person of the COE", dni="07655877"))

    with pytest.raises(IntegrityError):
        await session.commit()
    await session.rollback()


async def test_the_phone_of_a_person_is_optional(session: AsyncSession) -> None:
    """The roster does not always carry a phone, and a person is still a person."""
    session.add(Person(full_name="A person of the COE", dni="10203041"))
    await session.commit()

    session.add(Person(full_name="Another person of the COE", dni="10203042"))
    await session.commit()

    people = (await session.scalars(select(Person))).all()

    assert len(people) == 2
    assert all(person.phone is None for person in people)


async def test_the_dni_keeps_its_leading_zero(session: AsyncSession) -> None:
    """The DNI is a document and not a number: the zero is part of it."""
    session.add(Person(full_name="A person of the COE", dni="07655877"))
    await session.commit()

    person = (await session.scalars(select(Person))).one()

    assert person.dni == "07655877"


async def test_the_instant_of_a_row_is_utc(session: AsyncSession) -> None:
    """The instants the storage reads are instants of UTC."""
    session.add(Tracker(dev_eui="A1B2C3D4E5F60005"))
    await session.commit()

    tracker = (await session.scalars(select(Tracker))).one()

    assert tracker.created_at.tzinfo is not None
    assert tracker.created_at.utcoffset().total_seconds() == 0
    assert tracker.created_at <= utc_now()
