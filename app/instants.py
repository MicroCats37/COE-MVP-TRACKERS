"""The format of the instants of the service.

Every instant that the service publishes or persists is an instant in UTC,
written as ISO 8601 with the `Z` of the UTC — the same shape that the
platform of Nest writes: `2026-11-27T17:34:52.000Z`.

An absent instant is a **null** and not a text: a consumer that reads the
instant of a value that was never measured has to find the absence there and
not an empty string that it has to guess.

The module lives at the root of the package because the format is **shared**:
the application layer persists the instants of a payload and the presentation
layer publishes them, and neither of them owns the format of the other.
"""

from __future__ import annotations

from datetime import UTC, datetime

__all__ = ["iso_instant"]


def iso_instant(value: datetime | None) -> str | None:
    """The instant as ISO 8601 in UTC, or nothing when it is absent."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
