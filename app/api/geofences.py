"""The route of the geofences of the COE.

The route answers with the geofences and with the geometry they carry. The
geometry travels as it is stored: a GeoJSON geometry, translated exactly
once — by the importer that read it from the file of the deployment.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import coe_queries
from app.application.queries import CoeQueries
from app.presentation.alerts import GeofenceResponse, present_geofence
from app.presentation.envelope import SuccessEnvelope

__all__ = ["router"]

router = APIRouter(prefix="/geofences", tags=["geofences"])


@router.get(
    "",
    response_model=SuccessEnvelope[list[GeofenceResponse]],
    summary="The geofences of the COE",
)
async def geofences(
    queries: CoeQueries = Depends(coe_queries),
) -> SuccessEnvelope[list[GeofenceResponse]]:
    """The geofences of the COE, with the geometry they carry."""
    fences = await queries.geofences()
    return SuccessEnvelope[list[GeofenceResponse]](
        data=[present_geofence(geofence) for geofence in fences]
    )
