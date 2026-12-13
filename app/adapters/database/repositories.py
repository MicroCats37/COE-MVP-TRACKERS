"""The repositories of the context of the COE.

A repository is the only place that writes and reads a table. It owns the
session it is given and it commits its own writes, because the service is a
small one and a caller that has to remember to commit is a caller that will
forget it.

The failures the storage describes — a `dev_eui` that is already taken, a
position that is half a position — leave the repository as the failures of
the domain: a conflict and an invalid request, never a traceback of a driver.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database.models import (
    POSITION_SOURCE_UNKNOWN as INCIDENT_POSITION_SOURCE_UNKNOWN,
)
from app.adapters.database.models import (
    AlertEvent,
    ConfirmationReceipt,
    Geofence,
    Incident,
    Person,
    Tracker,
    TrackerAssignment,
    normalize_dev_eui,
    utc_now,
)
from app.errors import ConflictError, InvalidRequestError

__all__ = [
    "AlertRepository",
    "AssignmentRepository",
    "ConfirmationRepository",
    "GeofenceRepository",
    "IncidentRepository",
    "PersonRepository",
    "TrackerRepository",
]

# The status of an incident that is still happening.
INCIDENT_STATUS_OPEN = "open"

# The status of an incident whose reports stopped.
INCIDENT_STATUS_CLOSED = "closed"


class TrackerRepository:
    """The registry of the trackers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        dev_eui: str,
        *,
        name: str | None = None,
        is_active: bool = True,
    ) -> Tracker:
        """Writes a tracker.

        The identity is normalized before it is written, so a tracker that
        arrives with a different case is the tracker that is already there.
        """
        tracker = Tracker(dev_eui=normalize_dev_eui(dev_eui), name=name, is_active=is_active)
        self._session.add(tracker)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            raise ConflictError(
                f"A tracker with the dev_eui {tracker.dev_eui} already exists."
            ) from error
        await self._session.refresh(tracker)
        return tracker

    async def list_all(self) -> list[Tracker]:
        """Every tracker of the registry, inactive ones included."""
        result = await self._session.scalars(select(Tracker).order_by(Tracker.id))
        return list(result.all())

    async def list_active(self) -> list[Tracker]:
        """The trackers that are part of the active fleet."""
        result = await self._session.scalars(
            select(Tracker).where(Tracker.is_active.is_(True)).order_by(Tracker.id)
        )
        return list(result.all())

    async def get_by_id(self, tracker_id: int) -> Tracker | None:
        """A tracker by its identifier, or nothing when it does not exist."""
        return await self._session.get(Tracker, tracker_id)

    async def get_by_dev_eui(self, dev_eui: str) -> Tracker | None:
        """A tracker by the identity it reports, or nothing."""
        result = await self._session.scalars(
            select(Tracker).where(Tracker.dev_eui == normalize_dev_eui(dev_eui))
        )
        return result.first()

    async def set_active(self, tracker_id: int, is_active: bool) -> Tracker | None:
        """Opens or closes a tracker, and returns it."""
        tracker = await self.get_by_id(tracker_id)
        if tracker is None:
            return None
        tracker.is_active = is_active
        await self._session.commit()
        await self._session.refresh(tracker)
        return tracker

    async def update(
        self,
        tracker_id: int,
        *,
        name: str | None,
        is_active: bool,
    ) -> Tracker | None:
        """Writes the attributes that the seed owns, and returns the tracker."""
        tracker = await self.get_by_id(tracker_id)
        if tracker is None:
            return None
        tracker.name = name
        tracker.is_active = is_active
        await self._session.commit()
        await self._session.refresh(tracker)
        return tracker


class PersonRepository:
    """The people of the COE."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        full_name: str,
        *,
        dni: str,
        email: str | None = None,
        phone: str | None = None,
        quebrada: str | None = None,
        margin: str | None = None,
        geofence_id: int | None = None,
    ) -> Person:
        """Writes a person.

        The DNI is **required**: it is the identity of the person and two
        people cannot carry the same one. The phone is **optional**: the
        roster of the deployment does not always carry one.
        """
        person = Person(
            full_name=full_name,
            dni=dni,
            email=email,
            phone=phone,
            quebrada=quebrada,
            margin=margin,
            geofence_id=geofence_id,
        )
        self._session.add(person)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            identity = f"the DNI {person.dni}"
            if person.phone is not None:
                identity += f" and the phone {person.phone}"
            raise ConflictError(f"A person with {identity} already exists.") from error
        await self._session.refresh(person)
        return person

    async def update(
        self,
        person_id: int,
        *,
        full_name: str,
        dni: str,
        phone: str | None,
        quebrada: str | None,
        margin: str | None,
        geofence_id: int | None,
    ) -> Person | None:
        """Writes the attributes that the seed owns, and returns the person.

        A phone that is `None` **keeps** the one that the record carries:
        the roster does not always carry a phone and the seed never invents
        one — it never puts the DNI where the phone belongs.
        """
        person = await self.get_by_id(person_id)
        if person is None:
            return None
        person.full_name = full_name
        person.dni = dni
        if phone is not None:
            person.phone = phone
        person.quebrada = quebrada
        person.margin = margin
        person.geofence_id = geofence_id
        await self._session.commit()
        await self._session.refresh(person)
        return person

    async def list_all(self) -> list[Person]:
        """Every person of the COE."""
        result = await self._session.scalars(select(Person).order_by(Person.id))
        return list(result.all())

    async def get_by_id(self, person_id: int) -> Person | None:
        """A person by its identifier, or nothing when it does not exist."""
        return await self._session.get(Person, person_id)

    async def find_by_email(self, email: str) -> Person | None:
        """A person by the email it carries, or nothing."""
        result = await self._session.scalars(select(Person).where(Person.email == email))
        return result.first()

    async def find_by_dni(self, dni: str) -> Person | None:
        """A person by the DNI that identifies them, or nothing.

        The DNI is the identity of a person of the COE: it is the one value
        that tells two people apart, and it is the one the seed looks the
        person up with.
        """
        result = await self._session.scalars(select(Person).where(Person.dni == dni))
        return result.first()

    async def find_by_phone(self, phone: str) -> Person | None:
        """A person by the phone that reaches them, or nothing.

        The phone is **not** the identity of a brigadista — it is optional
        and it is not unique once it is empty — but it is the handle that
        finds the records that were written before the DNI existed.
        """
        result = await self._session.scalars(select(Person).where(Person.phone == phone))
        return result.first()


class AssignmentRepository:
    """The assignments between the people and the trackers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def assign(
        self,
        tracker_id: int,
        person_id: int,
        *,
        role: str | None = None,
        assigned_at: datetime | None = None,
    ) -> TrackerAssignment:
        """Assigns a tracker to a person.

        A pair that is already assigned is refused: the open assignment is
        the one the console shows and a second one would make the answer
        ambiguous.
        """
        assignment = TrackerAssignment(
            tracker_id=tracker_id,
            person_id=person_id,
            role=role,
            assigned_at=assigned_at or utc_now(),
        )
        self._session.add(assignment)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            raise ConflictError("The tracker is already assigned to that person.") from error
        await self._session.refresh(assignment)
        return assignment

    async def unassign(
        self,
        assignment_id: int,
        *,
        unassigned_at: datetime | None = None,
    ) -> TrackerAssignment | None:
        """Closes an assignment, and returns it."""
        assignment = await self._session.get(TrackerAssignment, assignment_id)
        if assignment is None:
            return None
        assignment.unassigned_at = unassigned_at or utc_now()
        await self._session.commit()
        await self._session.refresh(assignment)
        return assignment

    async def current_for_tracker(self, tracker_id: int) -> list[TrackerAssignment]:
        """The assignments that are open of a tracker."""
        result = await self._session.scalars(
            select(TrackerAssignment)
            .where(
                TrackerAssignment.tracker_id == tracker_id,
                TrackerAssignment.unassigned_at.is_(None),
            )
            .order_by(TrackerAssignment.assigned_at, TrackerAssignment.id)
        )
        return list(result.all())

    async def current_for_person(self, person_id: int) -> list[TrackerAssignment]:
        """The assignments that are open of a person."""
        result = await self._session.scalars(
            select(TrackerAssignment)
            .where(
                TrackerAssignment.person_id == person_id,
                TrackerAssignment.unassigned_at.is_(None),
            )
            .order_by(TrackerAssignment.assigned_at, TrackerAssignment.id)
        )
        return list(result.all())

    async def list_all(self) -> list[TrackerAssignment]:
        """Every assignment, the open ones and the closed ones."""
        result = await self._session.scalars(
            select(TrackerAssignment).order_by(TrackerAssignment.id)
        )
        return list(result.all())


class GeofenceRepository:
    """The geofences of the COE."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        name: str,
        geometry: dict[str, Any],
        *,
        description: str | None = None,
    ) -> Geofence:
        """Writes a geofence with the GeoJSON geometry it carries."""
        geofence = Geofence(name=name, description=description, geometry=geometry)
        self._session.add(geofence)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            raise ConflictError(f"A geofence named {name} already exists.") from error
        await self._session.refresh(geofence)
        return geofence

    async def update(
        self,
        geofence_id: int,
        *,
        name: str,
        geometry: dict[str, Any],
        description: str | None = None,
    ) -> Geofence | None:
        """Writes the attributes that the seed owns, and returns the geofence."""
        geofence = await self.get_by_id(geofence_id)
        if geofence is None:
            return None
        geofence.name = name
        geofence.geometry = geometry
        geofence.description = description
        await self._session.commit()
        await self._session.refresh(geofence)
        return geofence

    async def list_all(self) -> list[Geofence]:
        """Every geofence of the COE."""
        result = await self._session.scalars(select(Geofence).order_by(Geofence.id))
        return list(result.all())

    async def get_by_id(self, geofence_id: int) -> Geofence | None:
        """A geofence by its identifier, or nothing when it does not exist."""
        return await self._session.get(Geofence, geofence_id)

    async def get_by_name(self, name: str) -> Geofence | None:
        """A geofence by the name it carries, or nothing.

        The name is the identity of the fence, so it is the name the seed
        looks the fence up with.
        """
        result = await self._session.scalars(select(Geofence).where(Geofence.name == name))
        return result.first()


class AlertRepository:
    """The alerts that were persisted."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        dev_eui: str,
        event_type: str,
        *,
        occurred_at: datetime | None = None,
        tracker_id: int | None = None,
        severity: str | None = None,
        message: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        geofence_id: int | None = None,
        incident_id: int | None = None,
        data: dict[str, Any] | None = None,
    ) -> AlertEvent:
        """Persists an alert.

        The coordinates travel together: half a position is refused before
        the write, because an alert that claims a latitude and no longitude
        would make the console place a marker that no one measured.

        The incident is **optional**: an alert that belongs to no incident
        carries a null `incident_id`.
        """
        if (latitude is None) != (longitude is None):
            raise InvalidRequestError(
                "An alert carries a latitude and a longitude, or neither of them."
            )
        alert = AlertEvent(
            dev_eui=normalize_dev_eui(dev_eui),
            event_type=event_type,
            occurred_at=occurred_at or utc_now(),
            tracker_id=tracker_id,
            severity=severity,
            message=message,
            latitude=latitude,
            longitude=longitude,
            geofence_id=geofence_id,
            incident_id=incident_id,
            data=data,
        )
        self._session.add(alert)
        await self._session.commit()
        await self._session.refresh(alert)
        return alert

    async def list_by_incident(self, incident_id: int) -> list[AlertEvent]:
        """The alerts that describe an incident, the oldest first.

        The evidence of an incident is read from the alerts that point at it:
        the incident does not keep a copy of them, so the two never say
        different things about the same report.
        """
        result = await self._session.scalars(
            select(AlertEvent)
            .where(AlertEvent.incident_id == incident_id)
            .order_by(AlertEvent.occurred_at, AlertEvent.id)
        )
        return list(result.all())

    async def list_by_incidents(self, incident_ids: tuple[int, ...]) -> list[AlertEvent]:
        """The alerts of several incidents at once, the oldest first.

        One read answers the evidence of a whole page of incidents: a read
        per incident would ask the database the same question once and once
        again.
        """
        if not incident_ids:
            return []
        result = await self._session.scalars(
            select(AlertEvent)
            .where(AlertEvent.incident_id.in_(incident_ids))
            .order_by(AlertEvent.occurred_at, AlertEvent.id)
        )
        return list(result.all())

    async def get_by_id(self, alert_id: int) -> AlertEvent | None:
        """An alert by its identifier, or nothing when it does not exist."""
        return await self._session.get(AlertEvent, alert_id)

    async def list_for_tracker(self, tracker_id: int, *, limit: int = 100) -> list[AlertEvent]:
        """The alerts of a tracker, the most recent first."""
        result = await self._session.scalars(
            select(AlertEvent)
            .where(AlertEvent.tracker_id == tracker_id)
            .order_by(AlertEvent.occurred_at.desc(), AlertEvent.id.desc())
            .limit(limit)
        )
        return list(result.all())

    async def list_recent(self, *, limit: int = 100) -> list[AlertEvent]:
        """The alerts of the COE, the most recent first."""
        result = await self._session.scalars(
            select(AlertEvent)
            .order_by(AlertEvent.occurred_at.desc(), AlertEvent.id.desc())
            .limit(limit)
        )
        return list(result.all())

    async def list_by_dev_eui(self, dev_eui: str, *, limit: int = 100) -> list[AlertEvent]:
        """The alerts of one tracker, the most recent first.

        The identity is normalized before it is compared, so the alerts of a
        tracker are found with the identity in any shape it is written in.
        """
        result = await self._session.scalars(
            select(AlertEvent)
            .where(AlertEvent.dev_eui == normalize_dev_eui(dev_eui))
            .order_by(AlertEvent.occurred_at.desc(), AlertEvent.id.desc())
            .limit(limit)
        )
        return list(result.all())

    async def find_by_identity(
        self,
        dev_eui: str,
        event_type: str,
        occurred_at: datetime,
    ) -> AlertEvent | None:
        """The alert of an event that was already registered, or nothing.

        The identity of an alert is the tracker, the kind of the event and the
        instant it happened: the same event of the same tracker is one alert,
        and a confirmation that arrives twice does not register it twice.
        """
        result = await self._session.scalars(
            select(AlertEvent).where(
                AlertEvent.dev_eui == normalize_dev_eui(dev_eui),
                AlertEvent.event_type == event_type,
                AlertEvent.occurred_at == occurred_at,
            )
        )
        return result.first()


class IncidentRepository:
    """The incidents of the COE and the alerts that describe them."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        dev_eui: str,
        event_type: str,
        *,
        occurred_at: datetime,
        tracker_id: int | None = None,
        severity: str | None = None,
        message: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        position_source: str = INCIDENT_POSITION_SOURCE_UNKNOWN,
        last_known_position: dict[str, Any] | None = None,
        geofence_id: int | None = None,
        data: dict[str, Any] | None = None,
    ) -> Incident:
        """Opens an incident with its first report.

        The coordinates travel together: half a position is refused before
        the write, exactly as in the alerts.
        """
        if (latitude is None) != (longitude is None):
            raise InvalidRequestError(
                "An incident carries a latitude and a longitude, or neither of them."
            )
        incident = Incident(
            dev_eui=normalize_dev_eui(dev_eui),
            event_type=event_type,
            tracker_id=tracker_id,
            severity=severity,
            message=message,
            status=INCIDENT_STATUS_OPEN,
            occurrences=0,
            first_occurred_at=occurred_at,
            last_occurred_at=occurred_at,
            latitude=latitude,
            longitude=longitude,
            position_source=position_source,
            last_known_position=last_known_position,
            geofence_id=geofence_id,
            data=data,
        )
        self._session.add(incident)
        await self._session.commit()
        await self._session.refresh(incident)
        return incident

    async def find_open(self, dev_eui: str, event_type: str) -> Incident | None:
        """The open incident of a tracker for a kind of event, or nothing.

        The identity is normalized before the comparison, so the incident is
        found with the identity in any shape it is written in.
        """
        result = await self._session.scalars(
            select(Incident).where(
                Incident.dev_eui == normalize_dev_eui(dev_eui),
                Incident.event_type == event_type,
                Incident.closed_at.is_(None),
            )
        )
        return result.first()

    async def record_occurrence(
        self,
        incident: Incident,
        *,
        occurred_at: datetime,
        severity: str | None = None,
        message: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        position_source: str | None = None,
        last_known_position: dict[str, Any] | None = None,
        geofence_id: int | None = None,
    ) -> Incident:
        """Counts one more report of the incident.

        The **last** report is the one that counts: the position of the
        incident is the position of the most recent report, because that is
        where the subject is now.

        A report that carried **no** coordinates does not erase the position
        that the incident had: the emergency is still where it was, and the
        source of the position says how old it is.
        """
        if (latitude is None) != (longitude is None):
            raise InvalidRequestError(
                "An incident carries a latitude and a longitude, or neither of them."
            )
        incident.occurrences += 1
        incident.last_occurred_at = occurred_at
        if severity is not None:
            incident.severity = severity
        if message is not None:
            incident.message = message
        if latitude is not None and longitude is not None:
            incident.latitude = latitude
            incident.longitude = longitude
        if position_source is not None:
            incident.position_source = position_source
        if last_known_position is not None:
            incident.last_known_position = last_known_position
        if geofence_id is not None:
            incident.geofence_id = geofence_id
        await self._session.commit()
        await self._session.refresh(incident)
        return incident

    async def confirm(self, incident: Incident, *, at: datetime) -> Incident:
        """Marks the incident as confirmed."""
        incident.confirmed_at = at
        await self._session.commit()
        await self._session.refresh(incident)
        return incident

    async def mark_handled(self, incident: Incident, *, at: datetime) -> Incident:
        """Marks the incident as attended by the operator.

        The step is **idempotent**: an incident that was already attended
        keeps the instant in which it was, because the moment in which the
        operator took it is the one that matters.
        """
        if incident.handled_at is None:
            incident.handled_at = at
            await self._session.commit()
            await self._session.refresh(incident)
        return incident

    async def close(self, incident: Incident, *, at: datetime) -> Incident:
        """Closes the incident."""
        incident.closed_at = at
        incident.status = INCIDENT_STATUS_CLOSED
        await self._session.commit()
        await self._session.refresh(incident)
        return incident

    async def close_stale(
        self,
        *,
        before: datetime,
        event_type: str | None = None,
        dev_eui: str | None = None,
    ) -> list[Incident]:
        """Closes the incidents whose last report is older than a moment.

        An incident that is not reported any more is closed: the operator
        reads the history of the emergencies that are over instead of a list
        of emergencies that never end.
        """
        statement = select(Incident).where(
            Incident.closed_at.is_(None),
            Incident.last_occurred_at < before,
        )
        if event_type is not None:
            statement = statement.where(Incident.event_type == event_type)
        if dev_eui is not None:
            statement = statement.where(Incident.dev_eui == normalize_dev_eui(dev_eui))
        result = await self._session.scalars(statement)
        stale = list(result.all())
        for incident in stale:
            incident.closed_at = before
            incident.status = INCIDENT_STATUS_CLOSED
        await self._session.commit()
        return stale

    async def get_by_id(self, incident_id: int) -> Incident | None:
        """An incident by its identifier, or nothing when it does not exist."""
        return await self._session.get(Incident, incident_id)

    async def list_recent(
        self,
        *,
        limit: int = 100,
        status: str = "all",
    ) -> list[Incident]:
        """The incidents of the COE, the most recent first."""
        statement = select(Incident)
        if status == "open":
            statement = statement.where(Incident.closed_at.is_(None))
        elif status == "closed":
            statement = statement.where(Incident.closed_at.is_not(None))
        result = await self._session.scalars(
            statement.order_by(Incident.last_occurred_at.desc(), Incident.id.desc()).limit(limit)
        )
        return list(result.all())

    async def list_by_dev_eui(
        self,
        dev_eui: str,
        *,
        limit: int = 100,
        status: str = "all",
    ) -> list[Incident]:
        """The incidents of one tracker, the most recent first."""
        statement = select(Incident).where(Incident.dev_eui == normalize_dev_eui(dev_eui))
        if status == "open":
            statement = statement.where(Incident.closed_at.is_(None))
        elif status == "closed":
            statement = statement.where(Incident.closed_at.is_not(None))
        result = await self._session.scalars(
            statement.order_by(Incident.last_occurred_at.desc(), Incident.id.desc()).limit(limit)
        )
        return list(result.all())

    async def list_open(self, *, limit: int = 100) -> list[Incident]:
        """The open incidents of the COE, the most recent first."""
        result = await self._session.scalars(
            select(Incident)
            .where(Incident.closed_at.is_(None))
            .order_by(Incident.last_occurred_at.desc(), Incident.id.desc())
            .limit(limit)
        )
        return list(result.all())

    async def list_open_by_dev_eui(self, dev_eui: str) -> list[Incident]:
        """The open incidents of one tracker, whatever their kind of event."""
        result = await self._session.scalars(
            select(Incident)
            .where(
                Incident.dev_eui == normalize_dev_eui(dev_eui),
                Incident.closed_at.is_(None),
            )
            .order_by(Incident.last_occurred_at.desc(), Incident.id.desc())
        )
        return list(result.all())


class ConfirmationRepository:
    """The receipts of the confirmations of the persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def claim(self, dev_eui: str, saved_at: datetime) -> bool:
        """Claims a confirmation, and answers whether it is the first one.

        The claim is **the** deduplication of the service: it is taken before
        anything is published and it is refused by the storage when the
        confirmation was already claimed. A confirmation that was claimed is
        never processed twice, and the console never receives the same
        refresh twice.
        """
        receipt = ConfirmationReceipt(dev_eui=normalize_dev_eui(dev_eui), saved_at=saved_at)
        self._session.add(receipt)
        try:
            await self._session.commit()
        except IntegrityError as error:
            await self._session.rollback()
            if "UNIQUE" not in str(error.orig).upper():
                raise
            return False
        return True

    async def release(self, dev_eui: str, saved_at: datetime) -> None:
        """Gives a claim back when the processing of the confirmation failed.

        A confirmation that was claimed and that could not be processed is a
        confirmation that nobody processed: the claim is given back so that
        a delivery of it can be processed and not be swallowed.
        """
        result = await self._session.scalars(
            select(ConfirmationReceipt).where(
                ConfirmationReceipt.dev_eui == normalize_dev_eui(dev_eui),
                ConfirmationReceipt.saved_at == saved_at,
            )
        )
        receipt = result.first()
        if receipt is None:
            return
        await self._session.delete(receipt)
        await self._session.commit()

    async def list_for(self, dev_eui: str) -> list[ConfirmationReceipt]:
        """The receipts of a tracker, the oldest first."""
        result = await self._session.scalars(
            select(ConfirmationReceipt)
            .where(ConfirmationReceipt.dev_eui == normalize_dev_eui(dev_eui))
            .order_by(ConfirmationReceipt.saved_at, ConfirmationReceipt.id)
        )
        return list(result.all())
