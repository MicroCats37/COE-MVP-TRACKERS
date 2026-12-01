"""The incidents of the COE: one fact that the operator acts upon.

A tracker that presses the SOS button keeps reporting it every minute, and
the deployment registers an **alert** for every one of those reports. The
operator does not face three emergencies: the operator faces one emergency
that was reported three times. The **incident** is that one emergency.

The rules of the grouping are the ones the console depends on:

- the incident opens with the **first** report of its kind. A single SOS that
  is never repeated is still an emergency, and a service that waits for a
  second report hides it exactly when it matters most;
- the reports of the **same tracker** and of the **same kind of event** that
  arrive inside the window belong to the same incident. The window is the
  time the operator is given to react, not a gap that separates two
  emergencies;
- the incident is **confirmed** when it reaches the threshold of the
  configuration. The confirmation says that the emergency is sustained and
  not a single report;
- the incident is **closed** when its reports stop: an incident that is not
  reported any more is over, and the operator reads a history of the
  emergencies that ended instead of a list of emergencies that never end.

The alerts are **not** lost: every report stays persisted and is attached to
its incident as its evidence. The grouping is a second reading of the same
facts, never a replacement of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from app.adapters.database import CoeContext, Database
from app.adapters.database.models import (
    POSITION_SOURCE_UNKNOWN,
    AlertEvent,
    Incident,
)
from app.errors import InvalidRequestError, ResourceNotFoundError

# The vocabulary of the source of the position lives with the tables that
# hold it, and the incidents use the very same one that the alerts use.
INCIDENT_POSITION_SOURCE_UNKNOWN = POSITION_SOURCE_UNKNOWN

__all__ = [
    "IncidentPublisher",
    "IncidentService",
    "RegisteredIncident",
]


@dataclass(frozen=True)
class RegisteredIncident:
    """The incident that was persisted, with the evidence that describes it."""

    incident: Incident
    alerts: tuple[AlertEvent, ...] = ()
    opened: bool = False
    handled: bool = False


class IncidentPublisher(Protocol):
    """The channel that publishes the incidents."""

    async def publish_incident(self, incident: RegisteredIncident) -> None:
        """Publishes the incident to whoever is listening."""


class IncidentService:
    """The grouping of the alerts of the COE into incidents.

    The service owns the rule and the storage owns the **one open incident**
    of a tracker for a kind of event: two processes that answer the same
    report at the same time cannot open two incidents, because the database
    refuses the second one.
    """

    def __init__(
        self,
        database: Database,
        publisher: IncidentPublisher | None = None,
        *,
        window_seconds: int = 300,
        confirmation_threshold: int = 3,
    ) -> None:
        self._database = database
        self._publisher = publisher
        self._window = timedelta(seconds=window_seconds)
        self._threshold = confirmation_threshold

    async def open(
        self,
        *,
        dev_eui: str,
        event_type: str,
        occurred_at: datetime,
        tracker_id: int | None = None,
        severity: str | None = None,
        message: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        position_source: str = INCIDENT_POSITION_SOURCE_UNKNOWN,
        last_known_position: dict[str, Any] | None = None,
        geofence_id: int | None = None,
    ) -> tuple[int | None, bool]:
        """Opens the incident of a report, and answers with its identifier.

        The report joins the incident that is **open** for the tracker and
        for the kind of the event, and it opens a new one when there is none
        or when the open one is older than the window. The answer says
        whether the incident was **opened** by this report, so the channel
        tells an opening apart from an update.

        The incident is opened **before** the alert that describes it: the
        alert carries the identifier of its incident and the incident
        carries the count of its reports, and the alert is the one that
        needs the identifier.

        The answer is the **identifier** and not the row: the row belongs to
        the session that read it, and the report that follows is written by
        another one.
        """
        async with self._database.session() as session:
            context = CoeContext.of(session)
            incident = await context.incidents.find_open(dev_eui, event_type)

            if incident is not None and self._is_stale(incident, occurred_at):
                # The reports stopped and later resumed: the emergency that
                # was open is over and this report opens another one.
                await context.incidents.close(incident, at=occurred_at)
                incident = None

            if incident is None:
                incident = await context.incidents.create(
                    dev_eui,
                    event_type,
                    occurred_at=occurred_at,
                    tracker_id=tracker_id,
                    severity=severity,
                    message=message,
                    latitude=latitude,
                    longitude=longitude,
                    position_source=position_source,
                    last_known_position=last_known_position,
                    geofence_id=geofence_id,
                )
                opened = True
            else:
                opened = False

            return incident.id, opened

    async def record(
        self,
        incident_id: int,
        *,
        occurred_at: datetime,
        opened: bool = False,
        severity: str | None = None,
        message: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        position_source: str | None = None,
        last_known_position: dict[str, Any] | None = None,
        geofence_id: int | None = None,
    ) -> RegisteredIncident:
        """Counts the report of an incident and publishes it.

        The incident is **confirmed** when it reaches the threshold of the
        configuration: the confirmation tells a sustained emergency from a
        single report.
        """
        async with self._database.session() as session:
            context = CoeContext.of(session)
            incident = await context.incidents.get_by_id(incident_id)
            if incident is None:
                raise InvalidRequestError("The incident of the report does not exist any more.")
            incident = await context.incidents.record_occurrence(
                incident,
                occurred_at=occurred_at,
                severity=severity,
                message=message,
                latitude=latitude,
                longitude=longitude,
                position_source=position_source,
                last_known_position=last_known_position,
                geofence_id=geofence_id,
            )
            if incident.confirmed_at is None and incident.occurrences >= self._threshold:
                incident = await context.incidents.confirm(incident, at=occurred_at)
            alerts = await context.alerts.list_by_incident(incident.id)

        registered = RegisteredIncident(
            incident=incident,
            alerts=tuple(alerts),
            opened=opened,
        )

        if self._publisher is not None:
            await self._publisher.publish_incident(registered)

        return registered

    async def handle(
        self,
        incident_id: int,
        *,
        at: datetime | None = None,
    ) -> RegisteredIncident:
        """Marks an incident as attended and publishes it.

        The step is idempotent: an incident that was already attended keeps
        the instant in which it was, because the moment in which the operator
        took it is the one that matters.
        """
        moment = at or datetime.now(UTC)
        async with self._database.session() as session:
            context = CoeContext.of(session)
            incident = await context.incidents.get_by_id(incident_id)
            if incident is None:
                raise ResourceNotFoundError(f"There is no incident with the id {incident_id}.")
            incident = await context.incidents.mark_handled(incident, at=moment)
            alerts = await context.alerts.list_by_incident(incident.id)

        registered = RegisteredIncident(
            incident=incident,
            alerts=tuple(alerts),
            handled=True,
        )

        if self._publisher is not None:
            await self._publisher.publish_incident(registered)

        return registered

    async def close_without_report(
        self,
        *,
        dev_eui: str,
        reported_types: frozenset[str],
        now: datetime | None = None,
    ) -> list[RegisteredIncident]:
        """Closes the incidents whose kind of event was not reported again.

        A tracker reports every minute, so the silence of an alarm is told
        by the reports that arrive **without** it: the emergency of a tracker
        that reports its position and its battery and nothing else is over.
        The closure is immediate and it does not wait for a window to pass.

        An incident of a kind of event that **was** reported stays open: the
        tracker is still sending that alarm and the emergency is alive.
        """
        moment = now or datetime.now(UTC)
        async with self._database.session() as session:
            context = CoeContext.of(session)
            open_incidents = await context.incidents.list_open_by_dev_eui(dev_eui)
            closed = []
            for incident in open_incidents:
                if incident.event_type in reported_types:
                    continue
                closed_incident = await context.incidents.close(incident, at=moment)
                alerts = await context.alerts.list_by_incident(closed_incident.id)
                closed.append(
                    RegisteredIncident(
                        incident=closed_incident,
                        alerts=tuple(alerts),
                        opened=False,
                    )
                )

        if self._publisher is not None:
            for incident in closed:
                await self._publisher.publish_incident(incident)

        return closed

    async def close_stale(self, *, now: datetime | None = None) -> list[RegisteredIncident]:
        """Closes the incidents whose reports stopped.

        The closure is a fact of the storage and not a guess: the incident
        that is not reported any more is closed when the service reads the
        incidents, so the operator sees the history of the emergencies that
        ended and not a list of emergencies that never end.
        """
        moment = now or datetime.now(UTC)
        boundary = moment - self._window
        async with self._database.session() as session:
            context = CoeContext.of(session)
            stale = await context.incidents.close_stale(before=boundary)
            closed = []
            for incident in stale:
                alerts = await context.alerts.list_by_incident(incident.id)
                closed.append(
                    RegisteredIncident(
                        incident=incident,
                        alerts=tuple(alerts),
                        opened=False,
                    )
                )

        if self._publisher is not None:
            for incident in closed:
                await self._publisher.publish_incident(incident)

        return closed

    def _is_stale(self, incident: Incident, occurred_at: datetime) -> bool:
        """Whether the incident is too old to receive this report.

        The window is measured from the **last** report of the incident: the
        emergency is alive while it keeps being reported, and the reports
        that resume after a longer silence are another emergency.
        """
        return occurred_at - incident.last_occurred_at > self._window
