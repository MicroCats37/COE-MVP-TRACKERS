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
    """A tracker of the registry of the fleet."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    name: str | None = None
    is_active: bool = Field(alias="isActive")
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")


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
    """The last known position of a tracker."""

    model_config = ConfigDict(populate_by_name=True)

    dev_eui: str = Field(alias="devEui")
    latitude: float
    longitude: float
    altitude: float | None = None
    is_gateway_location: bool | None = Field(default=None, alias="isGatewayLocation")
    at: str | None = None


class TrackerDetailResponse(BaseModel):
    """The detail of a tracker: the registry, its people and its position."""

    model_config = ConfigDict(populate_by_name=True)

    tracker: TrackerResponse
    assignments: list[AssignmentResponse]
    last_position: PositionResponse | None = Field(default=None, alias="lastPosition")


def present_tracker(tracker: Tracker) -> TrackerResponse:
    """A tracker of the registry, as the consumer reads it."""
    return TrackerResponse(
        id=tracker.id,
        dev_eui=tracker.dev_eui,
        name=tracker.name,
        is_active=tracker.is_active,
        created_at=iso_instant(tracker.created_at) or "",
        updated_at=iso_instant(tracker.updated_at) or "",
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


def present_position(position: TrackerPosition) -> PositionResponse:
    """The last known position of a tracker, as the consumer reads it."""
    return PositionResponse(
        dev_eui=position.dev_eui,
        latitude=position.latitude,
        longitude=position.longitude,
        altitude=position.altitude,
        is_gateway_location=position.is_gateway_location,
        at=iso_instant(position.at),
    )


def present_tracker_detail(detail: TrackerDetail) -> TrackerDetailResponse:
    """The detail of a tracker, as the consumer reads it."""
    return TrackerDetailResponse(
        tracker=present_tracker(detail.tracker),
        assignments=[
            present_assignment(assignment, detail.people.get(assignment.person_id))
            for assignment in detail.assignments
        ],
        last_position=(
            present_position(detail.last_position) if detail.last_position is not None else None
        ),
    )
