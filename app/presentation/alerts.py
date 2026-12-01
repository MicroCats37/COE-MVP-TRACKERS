"""The presenters of the alerts and of the geofences.

The history of the alerts answers with the alerts that were persisted, and
the geofences answer with the geometry they carry. The absence is explicit:
an alert without a position carries a null latitude and a null longitude, and
never a zero that nobody measured.

The alert of the **realtime** channel is another presenter of the same
module: it carries the context that the registration resolved — the geofence
that holds the event and the last known position with its age — and it never
invents a position that the event did not carry.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.database.models import AlertEvent, Geofence
from app.application.alerts import RegisteredAlert
from app.instants import iso_instant

__all__ = [
    "AlertResponse",
    "GeofenceResponse",
    "LastKnownPositionResponse",
    "RealtimeAlertResponse",
    "present_alert",
    "present_geofence",
    "present_realtime_alert",
]


class AlertResponse(BaseModel):
    """An alert that was persisted."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    tracker_id: int | None = Field(default=None, alias="trackerId")
    event_type: str = Field(alias="eventType")
    severity: str | None = None
    message: str | None = None
    occurred_at: str = Field(alias="occurredAt")
    latitude: float | None = None
    longitude: float | None = None
    geofence_id: int | None = Field(default=None, alias="geofenceId")
    # The incident that the alert belongs to. It is **optional**: an alert
    # that belongs to none carries a null value, and the consumer reads the
    # grouping from here.
    incident_id: int | None = Field(default=None, alias="incidentId")
    data: dict[str, Any] | None = None


class GeofenceResponse(BaseModel):
    """A geofence of the COE, with the geometry it carries."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    name: str
    description: str | None = None
    geometry: dict[str, Any]
    created_at: str = Field(alias="createdAt")
    updated_at: str = Field(alias="updatedAt")


def present_alert(alert: AlertEvent) -> AlertResponse:
    """An alert that was persisted, as the consumer reads it."""
    return AlertResponse(
        id=alert.id,
        dev_eui=alert.dev_eui,
        tracker_id=alert.tracker_id,
        event_type=alert.event_type,
        severity=alert.severity,
        message=alert.message,
        occurred_at=iso_instant(alert.occurred_at) or "",
        latitude=alert.latitude,
        longitude=alert.longitude,
        geofence_id=alert.geofence_id,
        incident_id=alert.incident_id,
        data=alert.data,
    )


def present_geofence(geofence: Geofence) -> GeofenceResponse:
    """A geofence of the COE, as the consumer reads it."""
    return GeofenceResponse(
        id=geofence.id,
        name=geofence.name,
        description=geofence.description,
        geometry=geofence.geometry,
        created_at=iso_instant(geofence.created_at) or "",
        updated_at=iso_instant(geofence.updated_at) or "",
    )


class LastKnownPositionResponse(BaseModel):
    """The last known position of a tracker, with the age of the measure."""

    model_config = ConfigDict(populate_by_name=True)

    latitude: float
    longitude: float
    at: str | None = None
    age_seconds: int | None = Field(default=None, alias="ageSeconds")


class RealtimeAlertResponse(BaseModel):
    """The alert that travels to the clients of the realtime channel.

    The coordinates are the position of the **event** or they are nothing at
    all: the last known position travels apart, under its own name and with
    the age that says how old it is. The geofence is the one that holds the
    event and it is nothing when the event was not in any of them.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: int
    dev_eui: str = Field(alias="devEui")
    tracker_id: int | None = Field(default=None, alias="trackerId")
    event_type: str = Field(alias="eventType")
    severity: str | None = None
    message: str | None = None
    occurred_at: str = Field(alias="occurredAt")
    latitude: float | None = None
    longitude: float | None = None
    geofence_id: int | None = Field(default=None, alias="geofenceId")
    geofence_name: str | None = Field(default=None, alias="geofenceName")
    # The incident that the alert belongs to, and it is the same identifier
    # that the `incident.opened` message carries: the client reads the
    # grouping from the alert and matches it with the incident.
    incident_id: int | None = Field(default=None, alias="incidentId")
    position_source: str = Field(alias="positionSource")
    last_known_position: LastKnownPositionResponse | None = Field(
        default=None, alias="lastKnownPosition"
    )
    events: list[dict[str, Any]] = Field(default_factory=list)


def present_realtime_alert(registered: RegisteredAlert) -> RealtimeAlertResponse:
    """The alert that was persisted, as the clients of the channel read it."""
    alert = registered.alert
    position = registered.last_known_position
    return RealtimeAlertResponse(
        id=alert.id,
        dev_eui=alert.dev_eui,
        tracker_id=alert.tracker_id,
        event_type=alert.event_type,
        severity=alert.severity,
        message=alert.message,
        occurred_at=iso_instant(alert.occurred_at) or "",
        latitude=alert.latitude,
        longitude=alert.longitude,
        geofence_id=alert.geofence_id,
        geofence_name=None if registered.geofence is None else registered.geofence.name,
        incident_id=alert.incident_id,
        position_source=registered.position_source,
        last_known_position=None
        if position is None
        else LastKnownPositionResponse(
            latitude=position.latitude,
            longitude=position.longitude,
            at=iso_instant(position.at),
            age_seconds=position.age_seconds,
        ),
        events=[dict(event) for event in registered.events],
    )
