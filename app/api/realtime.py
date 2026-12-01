"""The realtime channel of the COE.

The channel is a WebSocket: the console listens to it and receives the alerts
as they are persisted and the refreshes of the trackers as the deployment
confirms a persistence. The manager owns the connections — it accepts them,
it drops the ones that fail and it publishes one message per event to all of
them.

Two rules of the channel:

- the message of an alert carries the **structured events as they are**: the
  events stay an array and they keep their fields, because the console reads
  them as the decoder wrote them;
- the message never **invents** a position and never invents a geofence. An
  event without coordinates travels with null coordinates and without any
  geofence, and the last known position travels apart, with the age that says
  how old it is.

The channel carries **two kinds of message** and the `type` of the message
tells them apart: `alert.created` is the alert that was persisted and
`tracker.refreshed` is the state of a tracker that the deployment confirmed.
The message of the alert did not change: a consumer that reads the type of
the message keeps reading the alerts exactly as it did before.

The channel carries the **incidents** too, and they are the fact that the
operator acts upon: `incident.opened` is the incident that a report opened
and `incident.updated` is the incident that grew with another report. The
incident carries the alerts that describe it, so the console reads one
emergency that was reported three times and not three emergencies.
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.application.alerts import RegisteredAlert
from app.application.confirmations import TrackerRefresh
from app.application.incidents import RegisteredIncident
from app.presentation.alerts import present_realtime_alert
from app.presentation.confirmations import present_tracker_refresh
from app.presentation.incidents import present_realtime_incident

__all__ = ["AlertConnectionManager", "router"]

# The type of the messages that the channel publishes.
ALERT_MESSAGE_TYPE = "alert.created"
TRACKER_REFRESH_MESSAGE_TYPE = "tracker.refreshed"
INCIDENT_OPENED_MESSAGE_TYPE = "incident.opened"
INCIDENT_UPDATED_MESSAGE_TYPE = "incident.updated"
INCIDENT_HANDLED_MESSAGE_TYPE = "incident.handled"


class AlertConnectionManager:
    """The connections that receive the events of the COE.

    The manager is the **publisher** of the channel: it turns an alert that
    was persisted and a refresh of a tracker into the message of the channel
    and it sends it to every connection that is listening.

    The messages are sent one after the other and not all at once: two
    writes on the same connection at the same time interleave, and the
    console would read half of one message and half of the other.
    """

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    @property
    def connections(self) -> int:
        """How many clients are listening."""
        return len(self._connections)

    async def connect(self, websocket: WebSocket) -> None:
        """Accepts a connection and adds it to the ones that listen."""
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        """Drops a connection that is gone."""
        self._connections.discard(websocket)

    async def publish(self, alert: RegisteredAlert) -> None:
        """Publishes an alert that was persisted to every connection.

        A connection that fails is dropped and the others still receive the
        alert: one client that closed its browser is not the failure of the
        channel.
        """
        await self._broadcast(_message_of(alert))

    async def publish_tracker_refresh(self, refresh: TrackerRefresh) -> None:
        """Publishes the state of a tracker to every connection.

        The refresh is the answer of the service to a confirmation of the
        persistence: the console asks for the state of the tracker again
        without asking the storage of the telemetry.
        """
        await self._broadcast(_tracker_refresh_message(refresh))

    async def publish_incident(self, registered: RegisteredIncident) -> None:
        """Publishes an incident to every connection.

        The incident is the **fact** that the operator acts upon, and it
        carries the alerts that describe it. A report that repeats opens an
        update of the incident and not a second emergency: the console sees
        one fact that grows, and not a list of facts that are the same one.
        """
        await self._broadcast(_incident_message(registered))

    async def _broadcast(self, message: str) -> None:
        """Sends a message to every connection, and drops the broken ones."""
        async with self._lock:
            failed: list[WebSocket] = []
            for connection in tuple(self._connections):
                try:
                    await connection.send_text(message)
                except Exception:  # noqa: BLE001 - a broken client is not a failure
                    failed.append(connection)
            for connection in failed:
                self._connections.discard(connection)


def _message_of(alert: RegisteredAlert) -> str:
    """The message of the channel for one alert."""
    payload = {
        "type": ALERT_MESSAGE_TYPE,
        "alert": present_realtime_alert(alert).model_dump(mode="json", by_alias=True),
    }
    return json.dumps(payload)


def _tracker_refresh_message(refresh: TrackerRefresh) -> str:
    """The message of the channel for the state of a tracker."""
    payload = {
        "type": TRACKER_REFRESH_MESSAGE_TYPE,
        "tracker": present_tracker_refresh(refresh).model_dump(mode="json", by_alias=True),
    }
    return json.dumps(payload)


def _incident_message(registered: RegisteredIncident) -> str:
    """The message of the channel for an incident."""
    message_type = _incident_message_type(registered)
    payload = {
        "type": message_type,
        "incident": present_realtime_incident(registered).model_dump(mode="json", by_alias=True),
    }
    return json.dumps(payload)


def _incident_message_type(registered: RegisteredIncident) -> str:
    """The type of the message of an incident.

    The three types tell the three moments of an incident apart: the one
    that opened it, the one that grew it and the one that says that the
    operator took it.
    """
    if registered.opened:
        return INCIDENT_OPENED_MESSAGE_TYPE
    if registered.handled:
        return INCIDENT_HANDLED_MESSAGE_TYPE
    return INCIDENT_UPDATED_MESSAGE_TYPE


def alert_connections(websocket: WebSocket) -> AlertConnectionManager:
    """The manager of the connections, owned by the application.

    The manager lives in the state of the application, so the channel and the
    registration of the alerts share the very same one.
    """
    return websocket.app.state.realtime


router = APIRouter(prefix="/ws", tags=["realtime"])


@router.websocket("/alerts")
async def alerts_channel(
    websocket: WebSocket,
    manager: AlertConnectionManager = Depends(alert_connections),
) -> None:
    """The channel of the alerts of the COE.

    The channel only delivers: the client does not write anything into it,
    and the service answers with the alerts that it registers.
    """
    await manager.connect(websocket)
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)
