"""The dependencies the routes share."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database import CoeContext, Database
from app.adapters.influx import InfluxTelemetryRepository
from app.application.incidents import IncidentService
from app.application.queries import CoeQueries
from app.config import Settings

__all__ = [
    "app_settings",
    "coe_context",
    "coe_queries",
    "database",
    "incident_service",
    "session",
    "telemetry_repository",
]


def app_settings(request: Request) -> Settings:
    """The configuration the application was built with.

    The settings are read once, when the application is built, and they are
    kept in `app.state`. A route never reads the environment again, so the
    configuration of a running process cannot change under it.
    """
    return request.app.state.settings


def telemetry_repository(request: Request) -> InfluxTelemetryRepository:
    """The gateway of the telemetry that the application was built with.

    The gateway is opened with the process and closed with it, so every
    route reads the same connection and the same mapping of the schema of
    the deployment.
    """
    return request.app.state.telemetry


def database(request: Request) -> Database:
    """The database of the context of the COE.

    The database is opened with the process and closed with it, so every
    route reads the same file of the deployment.
    """
    return request.app.state.database


async def session(database: Database = Depends(database)) -> AsyncIterator[AsyncSession]:
    """A session of the database of the request.

    The session lives as long as the request does and it is closed with it:
    a session that outlives the request is a session that holds a
    connection of the pool for nothing.
    """
    async with database.session() as open_session:
        yield open_session


def coe_context(session: AsyncSession = Depends(session)) -> CoeContext:
    """The repositories of the context of the COE, over the session."""
    return CoeContext.of(session)


def coe_queries(
    context: CoeContext = Depends(coe_context),
    telemetry: InfluxTelemetryRepository = Depends(telemetry_repository),
) -> CoeQueries:
    """The queries of the console of the COE."""
    return CoeQueries(context, telemetry)


def incident_service(request: Request) -> IncidentService:
    """The service of the incidents that the application was built with.

    The service is built with the process and it is the one that owns the
    grouping of the alerts, so the route that marks an incident as attended
    writes through the very same service that opens the incidents.
    """
    return request.app.state.incident_service
