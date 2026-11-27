"""The tables of the context of the COE.

SQLite owns the **context** of the COE: the registry of the trackers, the
people, the assignments between them, the geofences and the alerts that were
persisted. It never owns the telemetry: InfluxDB owns that, and the service
only reads it.

The tables are the ones of the temporary service. They are **not** the tables
of the Nest platform: the platform is still in progress and this database is
disposable, so the schema is the smallest one that holds the context the COE
console reads.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.identities import normalize_dev_eui

__all__ = [
    "AlertEvent",
    "Base",
    "ConfirmationReceipt",
    "Geofence",
    "Person",
    "Tracker",
    "TrackerAssignment",
    "UtcDateTime",
    "normalize_dev_eui",
    "utc_now",
]


def utc_now() -> datetime:
    """The instant of the database, in UTC."""
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator[datetime]):
    """An instant that is **aware in Python** and **naive in SQLite**.

    SQLite has no timezone of its own, so the instant is stored as UTC
    without an offset. Reading it back attaches the UTC again, and every
    instant the service handles is an instant it can format.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


class Base(DeclarativeBase):
    """The base of the tables of the context."""


class Tracker(Base):
    """A tracker of the fleet.

    The identity is the `dev_eui`, and it is unique: a tracker that is
    reported twice is one tracker, not two. The flag of activity says whether
    the tracker is part of the fleet the console shows: an inactive tracker
    is kept — its history and its alerts are still there — but it is not
    offered as one of the active ones.
    """

    __tablename__ = "trackers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dev_eui: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("1"),
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class Person(Base):
    """A person of the COE.

    A person is the subject of an assignment: the console shows who carries
    a tracker and who carries it now.

    A brigadista of the COE carries the business data of the seed: the
    **phone** that reaches them, the **quebrada** they watch and the
    **margin** of that quebrada — the *derecha* or the *izquierda* of it.
    The `geofence_id` is the fence of that quebrada when the file of the
    deployment holds one: the names of the file and the names of the COE do
    not always agree, and the seed resolves them with the rule it documents.
    """

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True)
    quebrada: Mapped[str | None] = mapped_column(String(120), nullable=True)
    margin: Mapped[str | None] = mapped_column(String(40), nullable=True)
    geofence_id: Mapped[int | None] = mapped_column(
        ForeignKey("geofences.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class TrackerAssignment(Base):
    """The assignment of a person to a tracker.

    The assignment is **open** while `unassigned_at` is empty and **closed**
    once it carries the instant it ended. A pair of person and tracker may
    be open only once: the partial index below refuses a second open
    assignment of the same pair, and the history of the closed ones is kept.
    """

    __tablename__ = "tracker_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tracker_id: Mapped[int] = mapped_column(
        ForeignKey("trackers.id", ondelete="CASCADE"),
        nullable=False,
    )
    person_id: Mapped[int] = mapped_column(
        ForeignKey("people.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str | None] = mapped_column(String(80), nullable=True)
    assigned_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)
    unassigned_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)

    __table_args__ = (
        Index("tracker_assignments_tracker_id_idx", "tracker_id"),
        Index("tracker_assignments_person_id_idx", "person_id"),
        Index(
            "tracker_assignments_open_uq",
            "tracker_id",
            "person_id",
            unique=True,
            sqlite_where=text("unassigned_at IS NULL"),
        ),
    )


class Geofence(Base):
    """A geofence of the COE.

    The geometry is a **GeoJSON geometry** stored as it is: a `Polygon` with
    its exterior ring and its holes, or a `MultiPolygon`. The importer of the
    KMZ writes the geometry the file holds and the matcher of Phase 5 reads
    it with the same shape, so nothing is translated twice.

    The name is **unique**: it is the identity of the fence, and the seed
    writes the fence of a name once however many times it runs.
    """

    __tablename__ = "geofences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    geometry: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class AlertEvent(Base):
    """An alert that was persisted.

    The alert is written **before** it is published, so the history of the
    alerts survives a process that dies between the two.

    The tracker is nullable and the `dev_eui` is not: an alert reports the
    identity of its subject even when the tracker is unknown to the registry
    or when the tracker was removed. The coordinates are nullable as a pair:
    an alert without a position says so, and a half a position — a latitude
    and no longitude — is refused by the check below, because a marker in the
    sea is worse than no marker at all.
    """

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tracker_id: Mapped[int | None] = mapped_column(
        ForeignKey("trackers.id", ondelete="SET NULL"),
        nullable=True,
    )
    dev_eui: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str | None] = mapped_column(String(20), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    geofence_id: Mapped[int | None] = mapped_column(
        ForeignKey("geofences.id", ondelete="SET NULL"),
        nullable=True,
    )
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)

    __table_args__ = (
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL)"
            " OR (latitude IS NOT NULL AND longitude IS NOT NULL)",
            name="alerts_position_pair_ck",
        ),
        Index("alerts_tracker_id_occurred_at_idx", "tracker_id", "occurred_at"),
        Index("alerts_occurred_at_idx", "occurred_at"),
    )


class ConfirmationReceipt(Base):
    """The receipt of a confirmation of the persistence.

    The receipt is the **state of the deduplication**. The delivery of MQTT
    is at least once and the same confirmation arrives again after every
    reconnection of the broker, so the service has to remember which
    confirmations it already processed.

    The identity of a receipt is the pair of the tracker and the instant of
    the persistence, and it is **unique**: the second claim of the same pair
    is refused by the storage itself, and not by a rule of the application
    that two processes could disagree about.
    """

    __tablename__ = "confirmation_receipts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dev_eui: Mapped[str] = mapped_column(String(32), nullable=False)
    saved_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    received_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utc_now)

    __table_args__ = (
        UniqueConstraint(
            "dev_eui",
            "saved_at",
            name="confirmation_receipts_identity_uq",
        ),
        Index("confirmation_receipts_dev_eui_idx", "dev_eui"),
    )
