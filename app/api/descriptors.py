"""The route of the descriptors of the telemetry.

The descriptors travel **apart** from the values: the route answers with the
catalog of the fields of the schema of the deployment, and the routes of the
telemetry answer with the values alone. A consumer reads the catalog once per
schema and it never finds a label inside a point of a history.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import coe_queries
from app.application.queries import CoeQueries
from app.presentation.descriptors import DescriptorResponse, present_descriptors
from app.presentation.envelope import SuccessEnvelope

__all__ = ["router"]

router = APIRouter(prefix="/descriptors", tags=["descriptors"])


@router.get(
    "",
    response_model=SuccessEnvelope[DescriptorResponse],
    summary="The descriptors of the schema of the telemetry",
)
async def descriptors(
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[DescriptorResponse]:
    """The catalog of the fields that the deployment writes.

    The keys of the fields are the ones of the deployment, so the catalog
    describes the fields that the storage **really** holds.
    """
    return SuccessEnvelope[DescriptorResponse](data=present_descriptors(queries.descriptors()))
