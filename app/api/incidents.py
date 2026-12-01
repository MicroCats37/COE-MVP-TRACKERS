"""The route of the history of the incidents.

The route answers with the incidents that were persisted. An incident is the
**fact** that the operator acts upon and it carries the alerts that describe
it: the consumer reads one emergency that was reported three times and not
three emergencies.

The alerts themselves are still there, in their own route: the grouping is a
second reading of the same facts and never a replacement of them.

The query of the route is a **whitelist**: a parameter that the route does
not declare is refused, exactly like the platform of Nest refuses it.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import coe_queries
from app.api.query import enforce_query_whitelist
from app.application.queries import CoeQueries
from app.errors import InvalidRequestError
from app.presentation.envelope import SuccessEnvelope
from app.presentation.incidents import IncidentResponse, present_incident

__all__ = ["router"]

router = APIRouter(prefix="/incidents", tags=["incidents"])

# The largest number of incidents that a read of the history answers with.
_MAX_INCIDENTS = 500

# The parameters that the route declares.
_INCIDENT_QUERY = ("devEui", "limit", "status")


@router.get(
    "",
    response_model=SuccessEnvelope[list[IncidentResponse]],
    summary="The history of the incidents",
)
async def incident_history(
    request: Request,
    dev_eui: Annotated[
        str | None,
        Query(
            alias="devEui",
            description="The tracker whose incidents are read. Every tracker when it is absent.",
        ),
    ] = None,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=_MAX_INCIDENTS,
            description="The largest number of incidents of the answer.",
        ),
    ] = 100,
    status: Annotated[
        str,
        Query(description="The state of the incidents that are read: `open` or `closed`."),
    ] = "all",
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[list[IncidentResponse]]:
    """The incidents of the COE, the most recent first.

    The array stays an array: the answer of the route is the list of the
    incidents and it is never folded into an object. Every incident carries
    the identifiers of the alerts that describe it.
    """
    enforce_query_whitelist(request, _INCIDENT_QUERY)
    if status not in {"all", "open", "closed"}:
        raise InvalidRequestError("The status of the incidents is not a valid one.")
    incidents = await queries.incident_history(dev_eui, limit, status=status)
    return SuccessEnvelope[list[IncidentResponse]](
        data=[present_incident(incident, alerts=alerts) for incident, alerts in incidents]
    )
