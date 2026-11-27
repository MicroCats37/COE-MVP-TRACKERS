"""The health route of the service.

The route answers whether the process is alive and configured. It touches
nothing: no database and no telemetry. A probe that depends on a dependency
reports the state of the dependency, not the state of the service, and that
is a different question that this service does not answer here.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app import __version__
from app.api.deps import app_settings
from app.config import Settings
from app.presentation.envelope import SuccessEnvelope

__all__ = ["HealthPayload", "router"]

router = APIRouter(tags=["health"])


class HealthPayload(BaseModel):
    """The answer of the health route."""

    status: Literal["ok"] = "ok"
    service: str
    environment: str
    version: str


@router.get(
    "/health",
    response_model=SuccessEnvelope[HealthPayload],
    summary="Liveness and configuration of the service",
)
async def health(settings: Settings = Depends(app_settings)) -> SuccessEnvelope[HealthPayload]:
    """Answers with the identity and the environment of the running service."""
    return SuccessEnvelope[HealthPayload](
        data=HealthPayload(
            service=settings.app_name,
            environment=settings.environment,
            version=__version__,
        )
    )
