"""The queries of the console of the COE.

The application layer is the only layer that knows the order of the work: it
asks the database for the context of the COE and InfluxDB for the telemetry, it
decides what the answer means and it hands the answer to the presenters.

It owns no transport and no shape of the wire: a route validates the request
and a presenter shapes the answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.adapters.database import CoeContext
from app.adapters.database.models import (
    AlertEvent,
    Geofence,
    Incident,
    Person,
    Tracker,
    TrackerAssignment,
)
from app.adapters.influx.models import (
    HistoryQuery,
    HistoryResult,
    LastValue,
)
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.application.descriptors import TelemetryDescriptors, build_descriptors
from app.application.trackers import TrackerPresence, tracker_presence
from app.errors import ResourceNotFoundError

__all__ = ["CoeQueries", "TrackerDetail"]


@dataclass(frozen=True)
class TrackerDetail:
    """The detail of a tracker: the registry, its people and its presence."""

    tracker: Tracker
    assignments: tuple[TrackerAssignment, ...] = ()
    people: dict[int, Person] = field(default_factory=dict)
    presence: TrackerPresence | None = None


class CoeQueries:
    """The reads of the console of the COE."""

    def __init__(self, context: CoeContext, telemetry: InfluxTelemetryRepository) -> None:
        self._context = context
        self._telemetry = telemetry

    async def active_trackers(self) -> list[Tracker]:
        """The trackers that are part of the active fleet.

        An inactive tracker is not part of it: its history and its alerts are
        still there, but the console does not offer it as one of the active
        ones.
        """
        return await self._context.trackers.list_active()

    async def tracker_detail(self, dev_eui: str) -> TrackerDetail:
        """The detail of a tracker of the registry.

        A tracker that the registry does not know does not exist for the
        console, and the route answers with a failure and not with an empty
        detail.
        """
        tracker = await self._context.trackers.get_by_dev_eui(dev_eui)
        if tracker is None:
            raise ResourceNotFoundError(f"There is no tracker with the dev_eui {dev_eui}.")
        assignments = await self._context.assignments.current_for_tracker(tracker.id)
        people: dict[int, Person] = {}
        for assignment in assignments:
            person = await self._context.people.get_by_id(assignment.person_id)
            if person is not None:
                people[assignment.person_id] = person
        presence = (await self.tracker_presences()).get(tracker.dev_eui.lower())
        return TrackerDetail(
            tracker=tracker,
            assignments=tuple(assignments),
            people=people,
            presence=presence,
        )

    async def history(self, query: HistoryQuery) -> HistoryResult:
        """The history of a tracker, in the mode that the query declares."""
        return await self._telemetry.history(query)

    async def last_value(self, dev_eui: str, field_key: str) -> LastValue:
        """The last value of one field of a tracker."""
        return await self._telemetry.last_value(dev_eui, field_key)

    async def last_values(self, dev_eui: str, field_keys: Sequence[str]) -> list[LastValue]:
        """The last values of several fields of a tracker."""
        return [await self._telemetry.last_value(dev_eui, key) for key in field_keys]

    def descriptors(self) -> TelemetryDescriptors:
        """The catalog of the fields of the telemetry of the deployment."""
        return build_descriptors(self._telemetry.mapping)

    async def alert_history(self, dev_eui: str | None, limit: int) -> list[AlertEvent]:
        """The alerts of the COE, or the alerts of one tracker."""
        if dev_eui is None:
            return await self._context.alerts.list_recent(limit=limit)
        return await self._context.alerts.list_by_dev_eui(dev_eui, limit=limit)

    async def tracker_presences(
        self,
        *,
        now: datetime | None = None,
        offline_after_seconds: int = 600,
    ) -> dict[str, TrackerPresence]:
        """The presence of every tracker of the fleet.

        The fleet is read with three queries and not with one per tracker: the
        position that the tracker measured, the position that the gateway
        measured and the last value that every tracker delivered.
        """
        moment = now or datetime.now(UTC)
        positions = await self._telemetry.last_positions()
        return {
            identity: tracker_presence(
                position,
                now=moment,
                offline_after_seconds=offline_after_seconds,
            )
            for identity, position in positions.items()
        }

    async def incident(
        self,
        incident_id: int,
    ) -> tuple[Incident, tuple[AlertEvent, ...]]:
        """One incident, with the alerts that describe it.

        An incident that the registry does not know does not exist for the
        console, and the route answers with a failure and not with an empty
        incident.
        """
        incident = await self._context.incidents.get_by_id(incident_id)
        if incident is None:
            raise ResourceNotFoundError(f"There is no incident with the id {incident_id}.")
        alerts = await self._context.alerts.list_by_incident(incident_id)
        return incident, tuple(alerts)

    async def incident_history(
        self,
        dev_eui: str | None,
        limit: int,
        *,
        status: str = "all",
    ) -> list[tuple[Incident, tuple[AlertEvent, ...]]]:
        """The incidents of the COE, or the incidents of one tracker.

        The answer carries the evidence of every incident: the incident is
        the fact and its alerts are the reports that describe it, and the
        consumer reads both without a second call. The evidence of the whole
        page is read with **one** query, not one per incident.
        """
        if dev_eui is None:
            incidents = await self._context.incidents.list_recent(limit=limit, status=status)
        else:
            incidents = await self._context.incidents.list_by_dev_eui(
                dev_eui,
                limit=limit,
                status=status,
            )

        alerts = await self._context.alerts.list_by_incidents(
            tuple(incident.id for incident in incidents)
        )
        grouped: dict[int, list[AlertEvent]] = {}
        for alert in alerts:
            if alert.incident_id is not None:
                grouped.setdefault(alert.incident_id, []).append(alert)

        return [(incident, tuple(grouped.get(incident.id, ()))) for incident in incidents]

    async def geofences(self) -> list[Geofence]:
        """The geofences of the COE."""
        return await self._context.geofences.list_all()
