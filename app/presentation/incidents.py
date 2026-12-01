"""The presenter of the incidents of the COE.

The incident is the **fact** that the operator acts upon, and it carries the
alerts that describe it: the evidence travels with the incident instead of
arriving as a separate message per report.

The evidence is read from the **alerts** that point at the incident, so the
incident and its alerts never say different things about the same report.

The rules of the shape are the ones of the rest of the wire:

- the absence is explicit: an incident without a position carries a null
  latitude and a null longitude, and never a zero that nobody measured;
- the instants are the ones of the UTC, formatted the way the rest of the
  service formats them;
- the alerts travel in the order they happened.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.database.models import AlertEvent, Incident
from app.application.incidents import RegisteredIncident
from app.instants import iso_instant

__all__ = [
    "IncidentAlertResponse",
    "IncidentResponse",
    "RealtimeIncidentResponse",
    "present_incident",
    "present_incident_alert",
    "present_realtime_incident",
]


class IncidentAlertResponse(BaseModel):
    """An alert that describes an incident."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    event_type: str = Field(alias="eventType")
    severity: str | None = None
    message: str | None = None
    occurred_at: str = Field(alias="occurredAt")
    latitude: float | None = None
    longitude: float | None = None
    geofence_id: int | None = Field(default=None, alias="geofenceId")


class IncidentResponse(BaseModel):
    """An incident that was persisted."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    tracker_id: int | None = Field(default=None, alias="trackerId")
    event_type: str = Field(alias="eventType")
    severity: str | None = None
    message: str | None = None
    status: str
    occurrences: int
    confirmed: bool
    first_occurred_at: str = Field(alias="firstOccurredAt")
    last_occurred_at: str = Field(alias="lastOccurredAt")
    confirmed_at: str | None = Field(default=None, alias="confirmedAt")
    closed_at: str | None = Field(default=None, alias="closedAt")
    handled: bool
    handled_at: str | None = Field(default=None, alias="handledAt")
    latitude: float | None = None
    longitude: float | None = None
    position_source: str = Field(alias="positionSource")
    last_known_position: dict[str, Any] | None = Field(
        default=None,
        alias="lastKnownPosition",
    )
    geofence_id: int | None = Field(default=None, alias="geofenceId")
    alerts: list[IncidentAlertResponse] = Field(default_factory=list)
    data: dict[str, Any] | None = None


class RealtimeIncidentResponse(BaseModel):
    """The incident that travels to the clients of the realtime channel."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    tracker_id: int | None = Field(default=None, alias="trackerId")
    event_type: str = Field(alias="eventType")
    severity: str | None = None
    message: str | None = None
    status: str
    occurrences: int
    confirmed: bool
    first_occurred_at: str = Field(alias="firstOccurredAt")
    last_occurred_at: str = Field(alias="lastOccurredAt")
    confirmed_at: str | None = Field(default=None, alias="confirmedAt")
    closed_at: str | None = Field(default=None, alias="closedAt")
    handled: bool
    handled_at: str | None = Field(default=None, alias="handledAt")
    latitude: float | None = None
    longitude: float | None = None
    position_source: str = Field(alias="positionSource")
    last_known_position: dict[str, Any] | None = Field(
        default=None,
        alias="lastKnownPosition",
    )
    geofence_id: int | None = Field(default=None, alias="geofenceId")
    alerts: list[IncidentAlertResponse] = Field(default_factory=list)


def present_incident_alert(alert: AlertEvent) -> IncidentAlertResponse:
    """An alert that describes an incident, as the consumer reads it."""
    return IncidentAlertResponse(
        id=alert.id,
        dev_eui=alert.dev_eui,
        event_type=alert.event_type,
        severity=alert.severity,
        message=alert.message,
        occurred_at=iso_instant(alert.occurred_at) or "",
        latitude=alert.latitude,
        longitude=alert.longitude,
        geofence_id=alert.geofence_id,
    )


def present_incident(
    incident: Incident,
    *,
    alerts: tuple[AlertEvent, ...] = (),
) -> IncidentResponse:
    """An incident that was persisted, as the consumer reads it."""
    return IncidentResponse(
        id=incident.id,
        dev_eui=incident.dev_eui,
        tracker_id=incident.tracker_id,
        event_type=incident.event_type,
        severity=incident.severity,
        message=incident.message,
        status=incident.status,
        occurrences=incident.occurrences,
        confirmed=incident.confirmed_at is not None,
        first_occurred_at=iso_instant(incident.first_occurred_at) or "",
        last_occurred_at=iso_instant(incident.last_occurred_at) or "",
        confirmed_at=iso_instant(incident.confirmed_at),
        closed_at=iso_instant(incident.closed_at),
        handled=incident.handled_at is not None,
        handled_at=iso_instant(incident.handled_at),
        latitude=incident.latitude,
        longitude=incident.longitude,
        position_source=incident.position_source,
        last_known_position=incident.last_known_position,
        geofence_id=incident.geofence_id,
        alerts=[present_incident_alert(alert) for alert in alerts],
        data=incident.data,
    )


def present_realtime_incident(registered: RegisteredIncident) -> RealtimeIncidentResponse:
    """The incident that was persisted, as the clients of the channel read it."""
    incident = registered.incident
    return RealtimeIncidentResponse(
        id=incident.id,
        dev_eui=incident.dev_eui,
        tracker_id=incident.tracker_id,
        event_type=incident.event_type,
        severity=incident.severity,
        message=incident.message,
        status=incident.status,
        occurrences=incident.occurrences,
        confirmed=incident.confirmed_at is not None,
        first_occurred_at=iso_instant(incident.first_occurred_at) or "",
        last_occurred_at=iso_instant(incident.last_occurred_at) or "",
        confirmed_at=iso_instant(incident.confirmed_at),
        closed_at=iso_instant(incident.closed_at),
        handled=incident.handled_at is not None,
        handled_at=iso_instant(incident.handled_at),
        latitude=incident.latitude,
        longitude=incident.longitude,
        position_source=incident.position_source,
        last_known_position=incident.last_known_position,
        geofence_id=incident.geofence_id,
        alerts=[present_incident_alert(alert) for alert in registered.alerts],
    )
