"""The adapter of the SQLite storage of the context of the COE.

The package owns the tables, the connection and the repositories. Nothing
else of the service knows how the context is stored.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.sqlite.database import Database, sqlite_url
from app.adapters.sqlite.kmz import (
    GeofenceImport,
    ImportedGeofence,
    KmzImportError,
    UnusableGeometry,
    import_geofences,
)
from app.adapters.sqlite.models import (
    AlertEvent,
    Base,
    ConfirmationReceipt,
    Geofence,
    Person,
    Tracker,
    TrackerAssignment,
    UtcDateTime,
    normalize_dev_eui,
    utc_now,
)
from app.adapters.sqlite.repositories import (
    AlertRepository,
    AssignmentRepository,
    ConfirmationRepository,
    GeofenceRepository,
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
    "ImportedGeofence",
    "KmzImportError",
    "Person",
    "PersonRepository",
    "Tracker",
    "TrackerAssignment",
    "TrackerRepository",
    "UnusableGeometry",
    "UtcDateTime",
    "import_geofences",
    "normalize_dev_eui",
    "sqlite_url",
    "utc_now",
]


@dataclass(frozen=True)
class CoeContext:
    """The six repositories of the context, over one session.

    The context is read and written through a session that lives as long as
    the request does, so the group is built per request and never shared
    between two of them.
    """

    trackers: TrackerRepository
    people: PersonRepository
    assignments: AssignmentRepository
    geofences: GeofenceRepository
    alerts: AlertRepository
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
            confirmations=ConfirmationRepository(session),
        )
