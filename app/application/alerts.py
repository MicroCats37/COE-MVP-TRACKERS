"""The alerts of the COE: they are persisted and then published.

An alert is **persisted before it is published**: the history of the alerts
survives a process that dies between the two, and the console that asks for
the history finds the alert that it never received over the channel.

Two rules of the flow are the ones that the console depends on:

- the geofence of an alert is resolved **only** from the coordinates that
  the event carried. An event without a position is not placed in a fence,
  because the last known position of the tracker is not where the event
  happened;
- an event without coordinates does not get a position. The service answers
  with the last known position of the tracker **and with the age of that
  position**, and it never fills the coordinates of the alert with them: the
  alert says where the event happened, or it says nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from app.adapters.database import CoeContext, Database
from app.adapters.database.models import AlertEvent
from app.adapters.influx.models import TrackerPosition
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.application.geofences import point_in_geometry
from app.application.incidents import IncidentService
from app.errors import InvalidRequestError, UpstreamUnavailableError
from app.instants import iso_instant

__all__ = [
    "AlertInput",
    "AlertPublisher",
    "AlertService",
    "GeofenceMatch",
    "LastKnownPosition",
    "POSITION_SOURCE_EVENT",
    "POSITION_SOURCE_LAST_KNOWN",
    "POSITION_SOURCE_UNKNOWN",
    "RegisteredAlert",
]

# Where the position of an alert comes from. The value travels with the
# alert, so the consumer reads where the position came from instead of
# guessing it.
POSITION_SOURCE_EVENT = "event"
POSITION_SOURCE_LAST_KNOWN = "last_known"
POSITION_SOURCE_UNKNOWN = "unknown"


@dataclass(frozen=True)
class AlertInput:
    """The alert that a producer asks the service to register.

    The coordinates are a pair: half a position is refused before anything
    is written, because a marker in the sea is worse than no marker at all.
    The events are the structured events of the decoder and they travel as
    they are: the service never folds them into the values of the alert.
    """

    dev_eui: str
    event_type: str
    occurred_at: datetime | None = None
    tracker_id: int | None = None
    severity: str | None = None
    message: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    events: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class GeofenceMatch:
    """The geofence that holds the position of an event."""

    id: int
    name: str


@dataclass(frozen=True)
class LastKnownPosition:
    """The last known position of a tracker, with the age of the measure.

    The age is what tells the consumer that the position is not where the
    tracker is now: it is where it was when it was measured.
    """

    latitude: float
    longitude: float
    at: datetime | None = None
    age_seconds: int | None = None


@dataclass(frozen=True)
class RegisteredAlert:
    """The alert that was persisted, with the context that was resolved."""

    alert: AlertEvent
    geofence: GeofenceMatch | None = None
    position_source: str = POSITION_SOURCE_UNKNOWN
    last_known_position: LastKnownPosition | None = None
    events: tuple[Mapping[str, Any], ...] = field(default=())


class AlertPublisher(Protocol):
    """The channel that publishes an alert that was persisted."""

    async def publish(self, alert: RegisteredAlert) -> None:
        """Publishes the alert to whoever is listening."""


class AlertService:
    """The registration of the alerts of the COE.

    The service owns the **whole** life of an alert: it is persisted, it is
    published and it is grouped into the incident it belongs to. The
    grouping lives here and not in the caller because the invariant belongs
    here too: **every alert that was persisted belongs to an incident**.
    """

    def __init__(
        self,
        database: Database,
        telemetry: InfluxTelemetryRepository,
        publisher: AlertPublisher,
        *,
        incidents: IncidentService | None = None,
    ) -> None:
        self._database = database
        self._telemetry = telemetry
        self._publisher = publisher
        self._incidents = incidents

    async def register(self, alert: AlertInput, *, now: datetime | None = None) -> RegisteredAlert:
        """Registers an alert: it is persisted and then published.

        The order is the contract of the service: the alert is written to the
        database **before** it travels to the clients of the channel, so a
        process that dies in between loses the publication and not the
        history.

        The incident that the alert belongs to is registered **after** the
        publication of the alert: the raw fact travels first and the
        grouping of the facts travels with it, so a client that reads the
        channel in order sees the alert and then the incident it produced.
        """
        moment = now or datetime.now(UTC)
        _refuse_a_half_position(alert)

        async with self._database.session() as session:
            context = CoeContext.of(session)
            match = await self._match(context, alert)
            fallback, source = await self._fallback(alert, moment)
            tracker_id = await self._tracker_of(context, alert)

            # The incident is opened **before** the alert: the alert carries
            # the identifier of its incident and the incident carries the
            # count of its reports.
            #
            # The incident carries the **context** of the position: where the
            # position comes from and the last known one when the report
            # carried no coordinates. An emergency without a place is an
            # emergency that nobody can answer.
            incident_id = None
            opened = False
            if self._incidents is not None:
                incident_id, opened = await self._incidents.open(
                    dev_eui=alert.dev_eui,
                    event_type=alert.event_type,
                    occurred_at=alert.occurred_at or moment,
                    tracker_id=tracker_id,
                    severity=alert.severity,
                    message=alert.message,
                    latitude=alert.latitude,
                    longitude=alert.longitude,
                    position_source=source,
                    last_known_position=_last_known_of(fallback),
                )

            persisted = await context.alerts.create(
                alert.dev_eui,
                alert.event_type,
                occurred_at=alert.occurred_at or moment,
                tracker_id=tracker_id,
                severity=alert.severity,
                message=_message_of(alert, source, fallback),
                latitude=alert.latitude,
                longitude=alert.longitude,
                geofence_id=None if match is None else match.id,
                incident_id=incident_id,
                data=_payload_of(alert, source, fallback),
            )
            registered = RegisteredAlert(
                alert=persisted,
                geofence=match,
                position_source=source,
                last_known_position=fallback,
                events=alert.events,
            )

        await self._publisher.publish(registered)

        if self._incidents is not None and incident_id is not None:
            await self._incidents.record(
                incident_id,
                occurred_at=persisted.occurred_at,
                opened=opened,
                severity=persisted.severity,
                message=persisted.message,
                latitude=persisted.latitude,
                longitude=persisted.longitude,
                position_source=source,
                last_known_position=_last_known_of(fallback),
                geofence_id=persisted.geofence_id,
            )

        return registered

    async def _match(self, context: CoeContext, alert: AlertInput) -> GeofenceMatch | None:
        """The geofence that holds the position of the event, if there is one.

        The geofence is resolved from the coordinates of the **event** and
        from nothing else. An event without a position is not placed in a
        fence: the last known position of the tracker is the context of the
        alert and not the place where the event happened.
        """
        if alert.latitude is None or alert.longitude is None:
            return None
        for geofence in await context.geofences.list_all():
            if point_in_geometry(alert.longitude, alert.latitude, geofence.geometry):
                return GeofenceMatch(id=geofence.id, name=geofence.name)
        return None

    async def _fallback(
        self, alert: AlertInput, moment: datetime
    ) -> tuple[LastKnownPosition | None, str]:
        """The last known position of the tracker, when the event carries none.

        The fallback is used **only** when the event carries no coordinates.
        The storage of the telemetry that does not answer means that there is
        no last known position to report, and the alert is persisted anyway:
        an alert is not lost because the storage of the telemetry is down.
        """
        if alert.latitude is not None and alert.longitude is not None:
            return None, POSITION_SOURCE_EVENT
        position = await self._last_position(alert.dev_eui)
        if position is None or position.at is None:
            return None, POSITION_SOURCE_UNKNOWN
        age = max(int((moment - position.at).total_seconds()), 0)
        return (
            LastKnownPosition(
                latitude=position.latitude,
                longitude=position.longitude,
                at=position.at,
                age_seconds=age,
            ),
            POSITION_SOURCE_LAST_KNOWN,
        )

    async def _last_position(self, dev_eui: str) -> TrackerPosition | None:
        """The last known position of a tracker, or nothing."""
        try:
            return await self._telemetry.last_position(dev_eui)
        except UpstreamUnavailableError:
            return None

    async def _tracker_of(self, context: CoeContext, alert: AlertInput) -> int | None:
        """The tracker of the registry that carries the alert, if there is one.

        The alert reports the identity of its subject even when the registry
        does not know it, so an unknown tracker leaves the alert without a
        tracker and never fails the registration.
        """
        if alert.tracker_id is not None:
            return alert.tracker_id
        tracker = await context.trackers.get_by_dev_eui(alert.dev_eui)
        return None if tracker is None else tracker.id


def _last_known_of(fallback: LastKnownPosition | None) -> dict[str, Any] | None:
    """The last known position, as the incident carries it.

    The measure travels with its age: the operator reads where the subject
    was and how old that measure is.
    """
    if fallback is None:
        return None
    return {
        "latitude": fallback.latitude,
        "longitude": fallback.longitude,
        "at": iso_instant(fallback.at),
        "ageSeconds": fallback.age_seconds,
    }


def _refuse_a_half_position(alert: AlertInput) -> None:
    """Refuses an alert that carries half a position."""
    if (alert.latitude is None) != (alert.longitude is None):
        raise InvalidRequestError(
            "An alert carries a latitude and a longitude, or neither of them."
        )


def _message_of(alert: AlertInput, source: str, fallback: LastKnownPosition | None) -> str | None:
    """The message of the alert, with the age of the position when it was needed."""
    note = _age_note(source, fallback)
    if note is None:
        return alert.message
    if not alert.message:
        return note
    return f"{alert.message} {note}"


def _age_note(source: str, fallback: LastKnownPosition | None) -> str | None:
    """The note that says where the position of the alert comes from.

    The note is written only when the event carried no coordinates: an event
    with a position needs no explanation of where it came from.
    """
    if source == POSITION_SOURCE_EVENT:
        return None
    if fallback is None:
        return "The alert carries no GPS coordinates and no last known position is available."
    return (
        "The alert carries no GPS coordinates; the last known position is "
        f"{_human_age(fallback.age_seconds)} old ({iso_instant(fallback.at)})."
    )


def _human_age(seconds: int | None) -> str:
    """The age of a measure, said the way a person says it."""
    if seconds is None:
        return "of an unknown age"
    if seconds < 60:
        return "less than a minute"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    days = hours // 24
    return f"{days} day{'s' if days != 1 else ''}"


def _payload_of(
    alert: AlertInput, source: str, fallback: LastKnownPosition | None
) -> dict[str, Any]:
    """The payload that travels with the alert.

    The payload holds the structured events of the decoder **as they are**,
    the source of the position and the last known position with its age. The
    coordinates of the alert are not repeated here: they are the position of
    the event or they are nothing at all.
    """
    return {
        "events": [dict(event) for event in alert.events],
        "positionSource": source,
        "lastKnownPosition": None
        if fallback is None
        else {
            "latitude": fallback.latitude,
            "longitude": fallback.longitude,
            "at": iso_instant(fallback.at),
            "ageSeconds": fallback.age_seconds,
        },
    }
