"""The routes of the incidents.

The routes answer with the incidents that were persisted. An incident is the
**fact** that the operator acts upon and it carries the alerts that describe
it: the consumer reads one emergency that was reported three times and not
three emergencies.

The alerts themselves are still there, in their own route: the grouping is a
second reading of the same facts and never a replacement of them.

There is **one** route that writes: the route that marks an incident as
attended. It is the only write of the service, and it is the one that the
operator needs.

The query of the routes is a **whitelist**: a parameter that the route does
not declare is refused, exactly like the platform of Nest refuses it.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import coe_queries, incident_service
from app.api.query import enforce_query_whitelist
from app.application.incidents import IncidentService
from app.application.queries import CoeQueries
from app.errors import InvalidRequestError
from app.presentation.envelope import SuccessEnvelope
from app.presentation.incidents import IncidentResponse, present_incident

__all__ = ["router"]

router = APIRouter(prefix="/incidents", tags=["incidents"])

# The largest number of incidents that a read of the history answers with.
_MAX_INCIDENTS = 500

# The parameters that the route of the history declares.
_INCIDENT_QUERY = ("devEui", "limit", "status")

# The parameters that the route of the handling declares. It declares none:
# the route takes the identifier of the incident in the path.
_HANDLE_QUERY: tuple[str, ...] = ()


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


@router.get(
    "/{incident_id}",
    response_model=SuccessEnvelope[IncidentResponse],
    summary="One incident",
)
async def incident_detail(
    incident_id: int,
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[IncidentResponse]:
    """One incident, with the alerts that describe it.

    It is the read that comes before the handling: the consumer reads the
    emergency and its evidence and then marks it as attended.
    """
    incident, alerts = await queries.incident(incident_id)
    return SuccessEnvelope[IncidentResponse](data=present_incident(incident, alerts=alerts))


@router.post(
    "/{incident_id}/handle",
    response_model=SuccessEnvelope[IncidentResponse],
    summary="The handling of an incident",
)
async def handle_incident(
    request: Request,
    incident_id: int,
    incidents: IncidentService = Depends(incident_service),
) -> SuccessEnvelope[IncidentResponse]:
    """Marks an incident as attended by the operator.

    The step is **idempotent**: an incident that was already attended keeps
    the instant in which it was, because the moment in which the operator
    took it is the one that matters.
    """
    enforce_query_whitelist(request, _HANDLE_QUERY)
    registered = await incidents.handle(incident_id)
    return SuccessEnvelope[IncidentResponse](
        data=present_incident(registered.incident, alerts=registered.alerts)
    )
