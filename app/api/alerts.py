"""The route of the history of the alerts.

The route answers with the alerts that were persisted. The alert is written
before it is published, so the history survives a process that dies between
the two.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import coe_queries
from app.api.query import enforce_query_whitelist
from app.application.queries import CoeQueries
from app.presentation.alerts import AlertResponse, present_alert
from app.presentation.envelope import SuccessEnvelope

__all__ = ["router"]

router = APIRouter(prefix="/alerts", tags=["alerts"])

# The largest number of alerts that a read of the history answers with.
_MAX_ALERTS = 500

# The parameters that the route declares.
_ALERT_QUERY = ("devEui", "limit")


@router.get(
    "",
    response_model=SuccessEnvelope[list[AlertResponse]],
    summary="The history of the alerts",
)
async def alert_history(
    request: Request,
    dev_eui: Annotated[
        str | None,
        Query(
            alias="devEui",
            description="The tracker whose alerts are read. Every tracker when it is absent.",
        ),
    ] = None,
    limit: Annotated[
        int,
        Query(ge=1, le=_MAX_ALERTS, description="The largest number of alerts of the answer."),
    ] = 100,
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[list[AlertResponse]]:
    """The alerts of the COE, the most recent first.

    The array stays an array: the answer of the route is the list of the
    alerts and it is never folded into an object.
    """
    enforce_query_whitelist(request, _ALERT_QUERY)
    alerts = await queries.alert_history(dev_eui, limit)
    return SuccessEnvelope[list[AlertResponse]](data=[present_alert(alert) for alert in alerts])
