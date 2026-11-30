"""The confirmations of the persistence: what the service does with them.

Node-RED persists the telemetry in InfluxDB and publishes a confirmation of
what it persisted. The service answers that confirmation with the **state of
the tracker**: it reads the last values and the last position from InfluxDB
and it publishes a refresh of the tracker to the console.

The rules of the flow are the ones that the console depends on:

- a confirmation that is **invalid**, that describes a persistence that
  **failed**, that belongs to a tracker that the registry does not know or
  that is **not active** produces **no event at all**;
- a confirmation that was **already processed** produces no event either:
  the delivery of MQTT is at least once and the same confirmation arrives
  again after every reconnection of the broker;
- the values of the tracker are **read from the storage** and never taken
  from the confirmation: the confirmation says that the data is there, it
  does not carry the data;
- an alert is registered **only** when the events of the storage describe
  one. A confirmation of a routine persistence is not an alert.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from app.adapters.database import CoeContext, Database
from app.adapters.database.models import Tracker
from app.adapters.influx.models import LastValue, TelemetryEvent, TrackerPosition
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.mqtt.confirmations import (
    Confirmation,
    InvalidConfirmation,
    dev_eui_of_topic,
    parse_confirmation,
)
from app.application.alerts import AlertInput, AlertService
from app.application.events import is_alert, severity_of
from app.application.incidents import IncidentService
from app.errors import UpstreamUnavailableError

__all__ = [
    "ConfirmationOutcome",
    "ConfirmationService",
    "Outcome",
    "TrackerRefresh",
    "TrackerRefreshPublisher",
]


class Outcome(StrEnum):
    """What the service did with a confirmation."""

    ACCEPTED = "accepted"
    INVALID_TOPIC = "invalid_topic"
    INVALID_PAYLOAD = "invalid_payload"
    MISMATCHED_IDENTITY = "mismatched_identity"
    UNKNOWN_TRACKER = "unknown_tracker"
    INACTIVE_TRACKER = "inactive_tracker"
    DUPLICATE = "duplicate"
    FAILED = "failed"


@dataclass(frozen=True)
class ConfirmationOutcome:
    """The answer of the service to a confirmation.

    The answer says **what happened** and not only whether it happened: a
    confirmation that was refused because the tracker is not active is not
    the same answer as a confirmation that arrived twice.
    """

    outcome: Outcome
    dev_eui: str | None = None
    reason: str | None = None

    @property
    def accepted(self) -> bool:
        """Whether the confirmation produced an event of the console."""
        return self.outcome is Outcome.ACCEPTED


@dataclass(frozen=True)
class TrackerRefresh:
    """The state of a tracker that a confirmation announced."""

    dev_eui: str
    saved_at: datetime
    device_name: str | None = None
    last_values: tuple[LastValue, ...] = ()
    last_position: TrackerPosition | None = None


class TrackerRefreshPublisher(Protocol):
    """The channel that publishes the refresh of a tracker."""

    async def publish_tracker_refresh(self, refresh: TrackerRefresh) -> None:
        """Publishes the refresh to whoever is listening."""


class ConfirmationService:
    """The orchestration of the confirmations of the persistence."""

    def __init__(
        self,
        database: Database,
        telemetry: InfluxTelemetryRepository,
        alerts: AlertService,
        publisher: TrackerRefreshPublisher,
        *,
        topic: str,
        event_window_seconds: int = 300,
        incidents: IncidentService | None = None,
    ) -> None:
        self._database = database
        self._telemetry = telemetry
        self._alerts = alerts
        self._publisher = publisher
        self._topic = topic
        self._incidents = incidents
        self._event_window = timedelta(seconds=event_window_seconds)

    @property
    def topic(self) -> str:
        """The topic of the confirmations that the service listens to."""
        return self._topic

    async def handle(self, topic: str, payload: bytes) -> ConfirmationOutcome:
        """Handles a confirmation of the persistence.

        The answer is always an answer: a message that the service refuses
        is refused with a reason and it never fails the transport that
        delivered it.
        """
        identity = dev_eui_of_topic(topic, self._topic)
        if identity is None:
            return ConfirmationOutcome(
                Outcome.INVALID_TOPIC,
                reason="the topic does not carry the identity of a tracker",
            )

        try:
            confirmation = parse_confirmation(payload)
        except InvalidConfirmation as error:
            return ConfirmationOutcome(
                Outcome.INVALID_PAYLOAD,
                dev_eui=identity,
                reason=str(error),
            )

        if confirmation.dev_eui != identity:
            return ConfirmationOutcome(
                Outcome.MISMATCHED_IDENTITY,
                dev_eui=identity,
                reason="the identity of the topic and the one of the payload do not agree",
            )

        async with self._database.session() as session:
            context = CoeContext.of(session)
            tracker = await context.trackers.get_by_dev_eui(confirmation.dev_eui)
            if tracker is None:
                return ConfirmationOutcome(
                    Outcome.UNKNOWN_TRACKER,
                    dev_eui=confirmation.dev_eui,
                    reason="the registry of the COE does not know the tracker",
                )
            if not tracker.is_active:
                return ConfirmationOutcome(
                    Outcome.INACTIVE_TRACKER,
                    dev_eui=confirmation.dev_eui,
                    reason="the tracker is not part of the active fleet",
                )
            claimed = await context.confirmations.claim(confirmation.dev_eui, confirmation.saved_at)

        if not claimed:
            return ConfirmationOutcome(
                Outcome.DUPLICATE,
                dev_eui=confirmation.dev_eui,
                reason="the confirmation was already processed",
            )

        try:
            return await self._process(confirmation, tracker)
        except Exception:
            await self._release(confirmation.dev_eui, confirmation.saved_at)
            raise

    async def _process(self, confirmation: Confirmation, tracker: Tracker) -> ConfirmationOutcome:
        """Reads the state of the tracker and publishes it."""
        values = await self._telemetry.last_values(confirmation.dev_eui)
        position = await self._last_position(confirmation.dev_eui)

        await self._publisher.publish_tracker_refresh(
            TrackerRefresh(
                dev_eui=confirmation.dev_eui,
                saved_at=confirmation.saved_at,
                device_name=confirmation.device_name,
                last_values=values,
                last_position=position,
            )
        )

        await self._register_alert(confirmation, tracker)

        return ConfirmationOutcome(Outcome.ACCEPTED, dev_eui=confirmation.dev_eui)

    async def _last_position(self, dev_eui: str) -> TrackerPosition | None:
        """The last known position of the tracker, or nothing.

        The storage of the telemetry that does not answer leaves the position
        empty: the refresh travels with the values that were read and it does
        not wait for a second read that may fail too.
        """
        try:
            return await self._telemetry.last_position(dev_eui)
        except UpstreamUnavailableError:
            return None

    async def _register_alert(self, confirmation: Confirmation, tracker: Tracker) -> None:
        """Registers the alert of the event, when the storage describes one.

        The alert comes from the **events of the storage** and from nothing
        else. A confirmation of a routine persistence produces no alert, and
        an event that was already registered is not registered twice.

        A confirmation that reports **no** alarm closes the incidents of the
        tracker that are waiting for one: the tracker reports every minute,
        so the silence of an alarm is told by the reports that arrive
        without it. The emergency is over the moment the tracker goes back
        to reporting its position and its battery.
        """
        events = await self._alert_events(confirmation)
        if events is None:
            # The storage did not answer: nothing is known about the alarms
            # of the tracker and nothing is closed.
            return

        reported = await self._register_alerts(events, confirmation, tracker)
        await self._close_unreported(confirmation.dev_eui, reported)

    async def _register_alerts(
        self,
        events: list[TelemetryEvent],
        confirmation: Confirmation,
        tracker: Tracker,
    ) -> frozenset[str]:
        """Registers the alerts of the events, and answers with their kinds.

        The kinds that are answered are the ones that were **registered** by
        this confirmation: an event that was already registered is not a new
        report of the alarm, and a confirmation that repeats an old alarm
        does not keep an incident alive.
        """
        if not events:
            return frozenset()

        event = max(events, key=lambda item: item.at)
        event_type = event.type or ""
        async with self._database.session() as session:
            context = CoeContext.of(session)
            existing = await context.alerts.find_by_identity(
                confirmation.dev_eui, event_type, event.at
            )
        if existing is not None:
            return frozenset()

        latitude, longitude = self._coordinates_of(event)
        await self._alerts.register(
            AlertInput(
                dev_eui=confirmation.dev_eui,
                event_type=event_type,
                occurred_at=event.at,
                tracker_id=tracker.id,
                severity=severity_of(event.type),
                message=event.name,
                latitude=latitude,
                longitude=longitude,
                events=(_payload_of(event),),
            )
        )
        return frozenset({event_type})

    async def _close_unreported(
        self,
        dev_eui: str,
        reported: frozenset[str],
    ) -> None:
        """Closes the incidents of a tracker whose kind of event was not reported.

        The tracker keeps reporting every minute and the report that arrives
        without the alarm says that the emergency is over.
        """
        if self._incidents is None:
            return
        await self._incidents.close_without_report(
            dev_eui=dev_eui,
            reported_types=reported,
        )

    async def _alert_events(self, confirmation: Confirmation) -> list[TelemetryEvent] | None:
        """The events of the storage that are alerts, if the storage answered.

        The window is the one that surrounds the instant of the persistence:
        the event and the persistence happen in the same cycle of the tracker,
        and a window that is too wide would register an old event again.

        The answer is **nothing** when the storage did not answer, and an
        **empty list** when it answered and it holds no alarm. The two are
        not the same: a storage that is down says nothing about the alarms
        of the tracker, and the service must not close anything because of
        it.
        """
        try:
            events = await self._telemetry.events(
                confirmation.dev_eui,
                confirmation.saved_at - self._event_window,
                confirmation.saved_at + self._event_window,
            )
        except UpstreamUnavailableError:
            return None

        return [event for event in events if is_alert(event.type)]

    def _coordinates_of(self, event: TelemetryEvent) -> tuple[float | None, float | None]:
        """The coordinates that the **event** carried, or nothing.

        The position of an alert is the position of the event. The last known
        position of the tracker is the context of the alert and never the
        place where the event happened.
        """
        mapping = self._telemetry.mapping
        latitude = _number_of(event.values.get(mapping.latitude_field))
        longitude = _number_of(event.values.get(mapping.longitude_field))
        if latitude is None or longitude is None:
            return None, None
        return latitude, longitude

    async def _release(self, dev_eui: str, saved_at: datetime) -> None:
        """Gives the claim back when the processing of the confirmation failed.

        A confirmation that was claimed and that could not be processed is a
        confirmation that nobody processed: the claim is given back so that a
        delivery of it can be processed and not be swallowed.
        """
        async with self._database.session() as session:
            context = CoeContext.of(session)
            await context.confirmations.release(dev_eui, saved_at)


def _number_of(value: object) -> float | None:
    """A number of the telemetry."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _payload_of(event: TelemetryEvent) -> dict[str, object]:
    """The structured event, as it travels with the alert."""
    return {
        "eventId": event.event_id,
        "name": event.name,
        "type": event.type,
        "values": dict(event.values),
    }
