"""The adapter of the storage of the context of the COE.

The package owns the tables, the connection and the repositories. Nothing
else of the service knows how the context is stored.

The deployment reads from **PostgreSQL** and the URL of the database says
which one it is. The code of the tables, of the repositories and of the seed
is the same for every database: only the engine and the few things that the
dialects spell differently change.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.database.engine import Database, database_url, describe_url, sqlite_url
from app.adapters.database.kmz import (
    GeofenceImport,
    ImportedGeofence,
    KmzImportError,
    UnusableGeometry,
    import_geofences,
)
from app.adapters.database.models import (
    AlertEvent,
    Base,
    ConfirmationReceipt,
    Geofence,
    Incident,
    Person,
    Tracker,
    TrackerAssignment,
    UtcDateTime,
    normalize_dev_eui,
    utc_now,
)
from app.adapters.database.repositories import (
    AlertRepository,
    AssignmentRepository,
    ConfirmationRepository,
    GeofenceRepository,
    IncidentRepository,
    PersonRepository,
    TrackerRepository,
)

__all__ = [
    "AlertEvent",
    "AlertRepository",
    "AssignmentRepository",
    "Base",
    "CoeContext",
    "ConfirmationReceipt",
    "ConfirmationRepository",
    "Database",
    "Geofence",
    "GeofenceImport",
    "GeofenceRepository",
    "Incident",
    "IncidentRepository",
    "ImportedGeofence",
    "KmzImportError",
    "Person",
    "PersonRepository",
    "Tracker",
    "TrackerAssignment",
    "TrackerRepository",
    "UnusableGeometry",
    "UtcDateTime",
    "database_url",
    "describe_url",
    "import_geofences",
    "normalize_dev_eui",
    "sqlite_url",
    "utc_now",
]


@dataclass(frozen=True)
class CoeContext:
    """The seven repositories of the context, over one session.

    The context is read and written through a session that lives as long as
    the request does, so the group is built per request and never shared
    between two of them.
    """

    trackers: TrackerRepository
    people: PersonRepository
    assignments: AssignmentRepository
    geofences: GeofenceRepository
    alerts: AlertRepository
    incidents: IncidentRepository
    confirmations: ConfirmationRepository

    @classmethod
    def of(cls, session: AsyncSession) -> CoeContext:
        """The repositories of the context, over the session of a request."""
        return cls(
            trackers=TrackerRepository(session),
            people=PersonRepository(session),
            assignments=AssignmentRepository(session),
            geofences=GeofenceRepository(session),
            alerts=AlertRepository(session),
            incidents=IncidentRepository(session),
            confirmations=ConfirmationRepository(session),
        )
