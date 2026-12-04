"""The presenters of the registry of the trackers.

The presenters shape the answer of the registry: the tracker, the people
that carry it and the last known position of the telemetry. The absence is
always explicit: a tracker without a name carries a null name and not an
empty string.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.database.models import Person, Tracker, TrackerAssignment
from app.adapters.influx.models import TrackerPosition
from app.application.queries import TrackerDetail
from app.application.trackers import TRACKER_STATUS_OFFLINE, TrackerPresence
from app.instants import iso_instant

__all__ = [
    "AssignmentResponse",
    "PersonResponse",
    "PositionResponse",
    "TrackerDetailResponse",
    "TrackerResponse",
    "present_assignment",
    "present_person",
    "present_position",
    "present_tracker",
    "present_tracker_detail",
]


class TrackerResponse(BaseModel):
    """A tracker of the registry of the fleet.

    The `lastPosition` travels with it: the console paints the fleet with one
    answer and not with one call per tracker, and the `status` of the
    position says which trackers are talking.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    name: str | None = None
    is_active: bool = Field(alias="isActive")
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")
    last_position: PositionResponse | None = Field(default=None, alias="lastPosition")


class PersonResponse(BaseModel):
    """A person of the COE."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    full_name: str = Field(alias="fullName")
    email: str | None = None
    phone: str | None = None


class AssignmentResponse(BaseModel):
    """The assignment of a person to a tracker."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    role: str | None = None
    assigned_at: str = Field(alias="assignedAt")
    unassigned_at: str | None = Field(alias="unassignedAt")
    person: PersonResponse | None = None


class PositionResponse(BaseModel):
    """The last known position of a tracker.

    The `at` is the instant of the **measurement** and the `status` says
    whether the tracker is **talking now**: they are two different facts,
    because the position that the tracker measured with its own GNSS can be
    days old while the tracker keeps delivering values.
    """

    model_config = ConfigDict(populate_by_name=True)

    dev_eui: str = Field(alias="devEui")
    latitude: float
    longitude: float
    altitude: float | None = None
    is_gateway_location: bool | None = Field(default=None, alias="isGatewayLocation")
    at: str | None = None
    status: str = "offline"
    last_value_at: str | None = Field(default=None, alias="lastValueAt")
    age_seconds: int | None = Field(default=None, alias="ageSeconds")


class TrackerDetailResponse(BaseModel):
    """The detail of a tracker: the registry, its people and its position."""

    model_config = ConfigDict(populate_by_name=True)

    tracker: TrackerResponse
    assignments: list[AssignmentResponse]
    last_position: PositionResponse | None = Field(default=None, alias="lastPosition")


def present_tracker(
    tracker: Tracker,
    *,
    presence: TrackerPresence | None = None,
) -> TrackerResponse:
    """A tracker of the registry, as the consumer reads it."""
    return TrackerResponse(
        id=tracker.id,
        dev_eui=tracker.dev_eui,
        name=tracker.name,
        is_active=tracker.is_active,
        created_at=iso_instant(tracker.created_at) or "",
        updated_at=iso_instant(tracker.updated_at) or "",
        last_position=(
            None if presence is None else present_position(presence.position, presence=presence)
        ),
    )


def present_person(person: Person) -> PersonResponse:
    """A person of the COE, as the consumer reads it."""
    return PersonResponse(
        id=person.id,
        full_name=person.full_name,
        email=person.email,
        phone=person.phone,
    )


def present_assignment(
    assignment: TrackerAssignment,
    person: Person | None,
) -> AssignmentResponse:
    """An assignment and the person that carries the tracker.

    The person is **absent** when the registry does not know it: the
    assignment travels anyway, because the history of the assignment is the
    history of the tracker and not only the history of the person.
    """
    return AssignmentResponse(
        id=assignment.id,
        role=assignment.role,
        assigned_at=iso_instant(assignment.assigned_at) or "",
        unassigned_at=iso_instant(assignment.unassigned_at),
        person=present_person(person) if person is not None else None,
    )


def present_position(
    position: TrackerPosition | None,
    *,
    presence: TrackerPresence | None = None,
) -> PositionResponse | None:
    """The last known position of a tracker, as the consumer reads it.

    A tracker that never reported a position has none, and the answer says
    so instead of inventing a position that nobody measured.

    The `presence` carries the **status** of the tracker: the position says
    where the subject was and the status says whether it is talking now.
    """
    if position is None:
        return None
    return PositionResponse(
        dev_eui=position.dev_eui,
        latitude=position.latitude,
        longitude=position.longitude,
        altitude=position.altitude,
        is_gateway_location=position.is_gateway_location,
        at=iso_instant(position.at),
        status=TRACKER_STATUS_OFFLINE if presence is None else presence.status,
        last_value_at=(None if presence is None else iso_instant(presence.last_value_at)),
        age_seconds=None if presence is None else presence.age_seconds,
    )


def present_tracker_detail(detail: TrackerDetail) -> TrackerDetailResponse:
    """The detail of a tracker, as the consumer reads it."""
    return TrackerDetailResponse(
        tracker=present_tracker(detail.tracker, presence=detail.presence),
        assignments=[
            present_assignment(assignment, detail.people.get(assignment.person_id))
            for assignment in detail.assignments
        ],
        last_position=(
            None
            if detail.presence is None
            else present_position(detail.presence.position, presence=detail.presence)
        ),
    )
