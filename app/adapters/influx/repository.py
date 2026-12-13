"""The read-only gateway of the telemetry.

The gateway is what the rest of the service asks for: the history of a
tracker, the last value of a field and the last known position of a tracker.
It knows the Flux of the queries and the shape of the answers, and it
answers with the values of the adapter.

The gateway never writes. There is no method that writes a point and there
is no client that could: the storage of the telemetry belongs to the
deployment.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from datetime import datetime, timedelta

from app.adapters.influx.client import FluxExecutor
from app.adapters.influx.models import (
    HistoryQuery,
    HistoryResult,
    LastValue,
    TelemetryEvent,
    TelemetryPoint,
    TelemetryRow,
    TrackerPosition,
)
from app.adapters.influx.queries import (
    render_events_history,
    render_history,
    render_last_complete_device_fix,
    render_last_complete_gateway_position,
    render_last_positions,
    render_last_value,
    render_last_values,
    render_position_at,
)
from app.adapters.influx.results import (
    map_events,
    map_last_value,
    map_last_values,
    map_points,
    map_position,
    map_raw_rows,
)
from app.adapters.influx.schema import InfluxSchemaMapping
from app.errors import InvalidRequestError

__all__ = ["InfluxTelemetryRepository"]

# The identity of a tracker is hexadecimal. The characters that are left
# after the separators are gone are the ones of an identifier, and nothing
# else reaches the text of a query.
_IDENTITY_PATTERN = re.compile(r"^[0-9A-Za-z_.]{1,64}$")
_FIELD_PATTERN = re.compile(r"^[0-9A-Za-z_.\-]{1,64}$")
_FLEET_POSITION_CONCURRENCY = 4


def _identity(value: str) -> str:
    """The identity of a tracker, in the shape the telemetry carries.

    The registry of the trackers keeps the identity in upper case and the
    telemetry carries the tag in lower case, so the identity is folded to
    lower case before it is compared with the tag of the storage.
    """
    cleaned = value.strip().replace("-", "").replace(":", "").lower()
    if not _IDENTITY_PATTERN.match(cleaned):
        raise InvalidRequestError("The identity of the tracker is not a valid one.")
    return cleaned


def _field_key(value: str) -> str:
    """The key of a field of the telemetry."""
    cleaned = value.strip()
    if not _FIELD_PATTERN.match(cleaned):
        raise InvalidRequestError("The key of the field is not a valid one.")
    return cleaned


class InfluxTelemetryRepository:
    """The reads of the telemetry of InfluxDB."""

    def __init__(
        self,
        executor: FluxExecutor,
        mapping: InfluxSchemaMapping,
        *,
        bucket: str,
        last_value_lookback_hours: int = 168,
        position_lookback_hours: int = 8640,
        max_limit: int = 1000,
        max_events: int = 500,
    ) -> None:
        self._executor = executor
        self._mapping = mapping
        self._bucket = bucket
        self._last_value_lookback_hours = last_value_lookback_hours
        self._position_lookback_hours = position_lookback_hours
        self._max_limit = max_limit
        self._max_events = max_events

    @property
    def mapping(self) -> InfluxSchemaMapping:
        """The names of the schema of the deployment.

        The gateway is the only one that knows them, and the catalog of the
        descriptors is built with the very same mapping: a descriptor that
        names another field than the one the storage writes is a descriptor
        that lies.
        """
        return self._mapping

    async def history(self, query: HistoryQuery) -> HistoryResult:
        """The history of a tracker.

        The pagination is a window of **instants**: the first `limit`
        instants of the series after `offset`, the oldest first. The events
        that belong to the window are the ones that happened while it was
        open, and they keep their structure.
        """
        identity = _identity(query.dev_eui)
        limit = self._limit_of(query.limit)
        offset = max(query.offset, 0)
        if query.start >= query.stop:
            raise InvalidRequestError("The range of the history is empty.")

        fields = tuple(query.fields)
        telemetry_flux = render_history(
            self._mapping,
            bucket=self._bucket,
            dev_eui=identity,
            start=query.start,
            stop=query.stop,
            fields=fields,
            limit=limit,
            offset=offset,
            mode=query.mode,
        )
        telemetry_rows = await self._read(telemetry_flux)

        if query.mode == "raw":
            window, rows = self._raw_window(telemetry_rows, limit, offset)
        else:
            window, rows = self._series_window(telemetry_rows, limit, offset)

        events = await self._events_of(query, identity, window)
        return HistoryResult(
            mode=query.mode,
            points=tuple(window),
            events=events,
            rows=rows,
            limit=limit,
            offset=offset,
        )

    async def last_value(self, dev_eui: str, field_key: str) -> LastValue:
        """The last value of a field of a tracker.

        A field that was not measured in the window of the lookback answers
        with a null value: the adapter does not answer with a value of the
        past and pretends that it is the last one.
        """
        identity = _identity(dev_eui)
        field = _field_key(field_key)
        flux = render_last_value(
            self._mapping,
            bucket=self._bucket,
            dev_eui=identity,
            field_key=field,
            lookback_hours=self._last_value_lookback_hours,
        )
        rows = await self._read(flux)
        return map_last_value(rows, self._mapping, field)

    async def last_values(self, dev_eui: str) -> tuple[LastValue, ...]:
        """The last value of **every** field that the tracker measured.

        The fields are the ones that the deployment writes and the adapter
        does not name them: a tracker that measured its battery and its
        position at different instants has two last values and not one.
        """
        identity = _identity(dev_eui)
        flux = render_last_values(
            self._mapping,
            bucket=self._bucket,
            dev_eui=identity,
            lookback_hours=self._last_value_lookback_hours,
        )
        rows = await self._read(flux)
        return map_last_values(rows, self._mapping)

    async def events(
        self,
        dev_eui: str,
        start: datetime,
        stop: datetime,
        *,
        limit: int = 50,
    ) -> tuple[TelemetryEvent, ...]:
        """The structured events of a tracker that happened in a window.

        The events are the ones of the storage of the deployment and they
        keep their structure: an event is an event with its identity, its
        name and its type.
        """
        identity = _identity(dev_eui)
        if start >= stop:
            raise InvalidRequestError("The window of the events is empty.")
        flux = render_events_history(
            self._mapping,
            bucket=self._bucket,
            dev_eui=identity,
            start=start,
            stop=stop,
            limit=limit,
        )
        rows = await self._read(flux)
        return tuple(sorted(map_events(rows, self._mapping), key=lambda event: event.at))

    async def last_position(self, dev_eui: str) -> TrackerPosition | None:
        """The last known position of a tracker, or nothing.

        The position that the **tracker** measured with its own GPS is the
        one that the console reads, and the position of the gateway is the
        fallback: a tracker that never got a fix reports the position of the
        gateway that heard it, and that position is not where the subject is.

        Only the tracker that was asked for is read: the fleet is not read to
        answer for one tracker, and the position of one tracker is searched
        the same way that the fleet searches it, so both answer the same
        thing.
        """
        identity = _identity(dev_eui)
        return await self._position_of(identity)

    async def last_positions(self) -> dict[str, TrackerPosition]:
        """The last known position of every tracker of the fleet.

        The fleet is read with one query and every tracker is read with its
        own: the instants that every tracker reported, the instant of the
        last complete fix that the **device** reported and the position of
        that exact instant.

        The position of an instant is read with a window of a millisecond, so
        the coordinates and the flag that says who measured them always come
        from the **same** point. A flag of one instant and the coordinates of
        another one would say that the tracker measured a position that it
        never measured.
        """
        deliveries = self._instants(
            await self._read(
                render_last_positions(
                    self._mapping,
                    bucket=self._bucket,
                    lookback_hours=self._position_lookback_hours,
                )
            )
        )

        identities = sorted(deliveries)
        semaphore = asyncio.Semaphore(_FLEET_POSITION_CONCURRENCY)

        async def limited_position(identity: str) -> TrackerPosition | None:
            async with semaphore:
                return await self._position_of(identity)

        found = await asyncio.gather(*(limited_position(identity) for identity in identities))

        positions: dict[str, TrackerPosition] = {}
        for identity, position in zip(identities, found, strict=True):
            if position is None:
                continue
            positions[identity] = replace(
                position,
                last_delivery_at=deliveries[identity],
            )
        return positions

    async def _position_of(self, identity: str) -> TrackerPosition | None:
        """The position of a tracker: the one of the device, or the gateway's.

        The position that the **device** measured is the answer, and the
        position of the gateway is the fallback. The search is for the newest
        instant that carries the **whole** position: the two coordinates and
        the flag at the same time.

        A tracker whose GNSS failed carries the flag of the device and no
        coordinates, and that instant is not a position: it does not hide the
        fix that came before it and it is not the position of the tracker.
        """
        position = await self._last_position_of(identity, gateway=False)
        if position is not None:
            return position
        return await self._last_position_of(identity, gateway=True)

    async def _last_position_of(
        self,
        identity: str,
        *,
        gateway: bool,
    ) -> TrackerPosition | None:
        """The newest complete position measured by one source.

        ``last`` finds a candidate without loading the historical window. If
        the candidate has no complete coordinates, the next query ends before
        it and continues backwards until a complete position is found.
        """
        before: datetime | None = None
        while True:
            instant = await self._last_candidate(identity, gateway=gateway, before=before)
            if instant is None:
                return None
            position = await self._position_at(identity, instant)
            if position is not None and position.is_gateway_location is gateway:
                return position
            before = instant

    async def _last_candidate(
        self,
        identity: str,
        *,
        gateway: bool,
        before: datetime | None,
    ) -> datetime | None:
        """The newest source flag before an optional instant."""
        if gateway:
            flux = render_last_complete_gateway_position(
                self._mapping,
                bucket=self._bucket,
                dev_eui=identity,
                lookback_hours=self._position_lookback_hours,
                before=before,
            )
        else:
            flux = render_last_complete_device_fix(
                self._mapping,
                bucket=self._bucket,
                dev_eui=identity,
                lookback_hours=self._position_lookback_hours,
                before=before,
            )
        rows = await self._read(flux)
        if not rows:
            return None
        instant = rows[0].get("_time")
        return instant if isinstance(instant, datetime) else None

    def _instants(self, rows: list[dict[str, object]]) -> dict[str, datetime]:
        """The instant of the last delivery of every tracker.

        The **delivery** is the newest instant that the tracker reported: it
        says whether the tracker is talking and not where it is.
        """
        deliveries: dict[str, datetime] = {}
        for row in rows:
            identity = row.get(self._mapping.dev_eui_tag)
            instant = row.get("_time")
            if not isinstance(identity, str) or not identity.strip():
                continue
            if not isinstance(instant, datetime):
                continue
            key = identity.strip().lower()
            newest = deliveries.get(key)
            if newest is None or instant > newest:
                deliveries[key] = instant
        return deliveries

    async def _position_at(
        self,
        identity: str,
        instant: datetime | None,
    ) -> TrackerPosition | None:
        """The position of a tracker in one exact instant."""
        if instant is None:
            return None
        rows = await self._read(
            render_position_at(
                self._mapping,
                bucket=self._bucket,
                dev_eui=identity,
                instant=instant,
            )
        )
        return map_position(rows, self._mapping, identity)

    async def _read(self, flux: str) -> list[dict[str, object]]:
        """Runs the query and answers with the columns of the rows."""
        rows = await self._executor.query(flux)
        return [row.values for row in rows]

    def _limit_of(self, limit: int) -> int:
        """The limit of the query, inside the boundary of the service."""
        if limit < 1:
            raise InvalidRequestError("The limit of the history is not a valid one.")
        if limit > self._max_limit:
            raise InvalidRequestError(
                f"The limit of the history cannot be greater than {self._max_limit}."
            )
        return limit

    def _series_window(
        self,
        telemetry_rows: list[dict[str, object]],
        limit: int,
        offset: int,
    ) -> tuple[list[TelemetryPoint], tuple[TelemetryRow, ...]]:
        """The window of the history, as a series of instants."""
        points = sorted(map_points(telemetry_rows, self._mapping), key=lambda point: point.at)
        return points[offset : offset + limit], ()

    def _raw_window(
        self,
        telemetry_rows: list[dict[str, object]],
        limit: int,
        offset: int,
    ) -> tuple[list[TelemetryPoint], tuple[TelemetryRow, ...]]:
        """The window of the history, as the rows of the storage."""
        rows = sorted(map_raw_rows(telemetry_rows, self._mapping), key=lambda row: row.at)
        instants = sorted({row.at for row in rows})
        window = instants[offset : offset + limit]
        selected = set(window)
        kept = tuple(row for row in rows if row.at in selected)
        return [self._point_of(instant) for instant in window], kept

    async def _events_of(
        self,
        query: HistoryQuery,
        identity: str,
        window: list[TelemetryPoint],
    ) -> tuple[TelemetryEvent, ...]:
        """The events that happened while the window was open.

        The events are read for the span of the window and not for the range
        of the request: a range that holds more events than the service
        reads would hide the events of the window among the events of the
        rest of the range.

        A window without instants has no events: the events of the range are
        not shown next to a window that does not exist.

        The range of the events is **never empty**: a window of a single
        instant spans nothing, and the storage refuses a range that starts
        where it stops. The upper bound is widened by a second and the
        events that fall outside of the window are dropped afterwards, so
        the answer of the window is the same one in both cases.
        """
        if not query.include_events or not window:
            return ()
        first = window[0].at
        last = window[-1].at
        flux = render_events_history(
            self._mapping,
            bucket=self._bucket,
            dev_eui=identity,
            start=first,
            stop=last if last > first else last + timedelta(seconds=1),
            limit=self._max_events,
        )
        rows = await self._read(flux)
        events = [
            event
            for event in sorted(map_events(rows, self._mapping), key=lambda event: event.at)
            if first <= event.at <= last
        ]
        return tuple(events[-self._max_events :])

    @staticmethod
    def _point_of(instant: datetime) -> TelemetryPoint:
        """A point of the window that carries nothing but its instant."""
        return TelemetryPoint(at=instant)
