"""The routes of the trackers of the fleet.

The routes read the registry of the database and the telemetry of InfluxDB and they
answer with the envelope of the wire. They hold no rule of the domain: the
window of a history is validated here because it belongs to the request, and
everything else belongs to the application.

The query of every route is a **whitelist**: a parameter that the route does
not declare is refused, exactly like the platform of Nest refuses it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.adapters.influx.models import HistoryMode, HistoryQuery
from app.api.deps import app_settings, coe_queries
from app.api.query import enforce_query_whitelist
from app.application.queries import CoeQueries
from app.config import Settings
from app.errors import InvalidRequestError
from app.presentation.envelope import SuccessEnvelope
from app.presentation.telemetry import (
    HistoryResponse,
    LastValueResponse,
    present_history,
    present_last_value,
)
from app.presentation.trackers import (
    TrackerDetailResponse,
    TrackerResponse,
    present_tracker,
    present_tracker_detail,
)

__all__ = ["router"]

router = APIRouter(prefix="/trackers", tags=["trackers"])

# The window that a history reads when the request does not name one.
_DEFAULT_WINDOW_HOURS = 24

# The parameters that the route of the history declares.
_HISTORY_QUERY = ("from", "to", "mode", "fields", "limit", "offset", "includeEvents")

# The parameters that the routes of the last value declare.
_LAST_VALUE_QUERY = ("field",)


@router.get(
    "",
    response_model=SuccessEnvelope[list[TrackerResponse]],
    summary="The active trackers of the fleet",
)
async def list_active_trackers(
    queries: CoeQueries = Depends(coe_queries),
    settings: Settings = Depends(app_settings),
) -> SuccessEnvelope[list[TrackerResponse]]:
    """The trackers that are part of the fleet the console shows.

    An inactive tracker is not part of it: its history and its alerts are
    still there, but the console does not offer it as one of the active ones.

    Every tracker travels with its **last position** and with the **status**
    of that position: `online` while the tracker is delivering values and
    `offline` when the last one that it delivered is late. The console paints
    the fleet with one answer and not with one call per tracker.
    """
    trackers = await queries.active_trackers()
    presences = await queries.tracker_presences(
        offline_after_seconds=settings.tracker_offline_after_seconds,
    )
    return SuccessEnvelope[list[TrackerResponse]](
        data=[
            present_tracker(tracker, presence=presences.get(tracker.dev_eui.lower()))
            for tracker in trackers
        ]
    )


@router.get(
    "/{dev_eui}",
    response_model=SuccessEnvelope[TrackerDetailResponse],
    summary="The detail of one tracker",
)
async def tracker_detail(
    dev_eui: str,
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[TrackerDetailResponse]:
    """The tracker, the people that carry it and its last known position."""
    detail = await queries.tracker_detail(dev_eui)
    return SuccessEnvelope[TrackerDetailResponse](data=present_tracker_detail(detail))


@router.get(
    "/{dev_eui}/history",
    response_model=SuccessEnvelope[HistoryResponse],
    summary="The history of one tracker",
)
async def tracker_history(
    request: Request,
    dev_eui: str,
    mode: Annotated[
        HistoryMode,
        Query(description="The shape of the answer: `series` or `raw`."),
    ] = "series",
    date_from: Annotated[
        datetime | None,
        Query(alias="from", description="The lower bound of the window, in ISO 8601."),
    ] = None,
    date_to: Annotated[
        datetime | None,
        Query(alias="to", description="The upper bound of the window, in ISO 8601."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        Query(description="The fields the answer holds. Every field when it is absent."),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, description="The largest number of instants of the window."),
    ] = 100,
    offset: Annotated[
        int,
        Query(ge=0, description="The number of instants the window skips."),
    ] = 0,
    include_events: Annotated[
        bool,
        Query(alias="includeEvents", description="Whether the events are read."),
    ] = True,
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[HistoryResponse]:
    """The history of a tracker, in the mode that the request asks for.

    The window is closed and it is required to be a real one: a window that
    ends before it starts is a malformed request and not an empty history.
    """
    enforce_query_whitelist(request, _HISTORY_QUERY)
    start, stop = _window_of(date_from, date_to)
    result = await queries.history(
        HistoryQuery(
            dev_eui=dev_eui,
            start=start,
            stop=stop,
            mode=mode,
            fields=tuple(fields or ()),
            include_events=include_events,
            limit=limit,
            offset=offset,
        )
    )
    return SuccessEnvelope[HistoryResponse](data=present_history(result))


@router.get(
    "/{dev_eui}/last-value",
    response_model=SuccessEnvelope[LastValueResponse],
    summary="The last value of one field of one tracker",
)
async def tracker_last_value(
    request: Request,
    dev_eui: str,
    field: Annotated[str, Query(min_length=1, description="The key of the field.")],
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[LastValueResponse]:
    """The last value of a field, with its type and the instant of it.

    A field that was never measured answers with a null value and a null
    instant: the service does not answer with a value of the past and
    pretends that it is the last one.
    """
    enforce_query_whitelist(request, _LAST_VALUE_QUERY)
    value = await queries.last_value(dev_eui, field)
    return SuccessEnvelope[LastValueResponse](data=present_last_value(value))


@router.get(
    "/{dev_eui}/last-values",
    response_model=SuccessEnvelope[list[LastValueResponse]],
    summary="The last values of the fields of one tracker",
)
async def tracker_last_values(
    request: Request,
    dev_eui: str,
    field: Annotated[
        list[str] | None,
        Query(description="The keys of the fields. Every known field when it is absent."),
    ] = None,
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[list[LastValueResponse]]:
    """The last value of every field that the request names.

    The array stays an array: the answer of the route is the list of the
    values and it is never folded into an object.
    """
    enforce_query_whitelist(request, _LAST_VALUE_QUERY)
    keys = list(field) if field else [known.field_key for known in queries.descriptors().fields]
    values = await queries.last_values(dev_eui, keys)
    return SuccessEnvelope[list[LastValueResponse]](
        data=[present_last_value(value) for value in values]
    )


def _window_of(date_from: datetime | None, date_to: datetime | None) -> tuple[datetime, datetime]:
    """The window of a history, with the default of the service.

    The window is closed and it is written in UTC: a request that names an
    instant without a zone names an instant of UTC.
    """
    stop = date_to or datetime.now(UTC)
    start = date_from or (stop - timedelta(hours=_DEFAULT_WINDOW_HOURS))
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if stop.tzinfo is None:
        stop = stop.replace(tzinfo=UTC)
    start = start.astimezone(UTC)
    stop = stop.astimezone(UTC)
    if start >= stop:
        raise InvalidRequestError("The window of the history ends before it starts.")
    return start, stop
