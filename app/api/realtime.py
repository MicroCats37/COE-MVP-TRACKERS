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
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.application.alerts import RegisteredAlert
from app.application.confirmations import TrackerRefresh
from app.presentation.alerts import present_realtime_alert
from app.presentation.confirmations import present_tracker_refresh

__all__ = ["AlertConnectionManager", "router"]

# The type of the messages that the channel publishes.
ALERT_MESSAGE_TYPE = "alert.created"
TRACKER_REFRESH_MESSAGE_TYPE = "tracker.refreshed"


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
