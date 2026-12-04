"""The presence of the trackers of the COE: where they are and whether they talk.

A tracker of the fleet is **online** while it delivers values and it is
**offline** when the last value that it delivered is late. The two are
different facts and the console reads both:

- the **position** says where the subject was the last time that it was
  measured, and it can be old: the position that the tracker measured with
  its own GNSS is the one that the console reads, and it can be days old
  when the tracker does not get a fix;
- the **status** says whether the tracker is talking now, and it is measured
  against the last value that it delivered.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.adapters.influx.models import TrackerPosition

__all__ = [
    "TRACKER_STATUS_OFFLINE",
    "TRACKER_STATUS_ONLINE",
    "TrackerPresence",
    "tracker_presence",
]

# The tracker is talking: the last value that it delivered is recent.
TRACKER_STATUS_ONLINE = "online"

# The tracker is not talking: the last value that it delivered is late.
TRACKER_STATUS_OFFLINE = "offline"


@dataclass(frozen=True)
class TrackerPresence:
    """The presence of a tracker: its position and whether it is talking."""

    position: TrackerPosition | None = None
    status: str = TRACKER_STATUS_OFFLINE
    last_value_at: datetime | None = None
    age_seconds: int | None = None


def tracker_presence(
    position: TrackerPosition | None,
    *,
    now: datetime,
    offline_after_seconds: int,
) -> TrackerPresence:
    """Whether a tracker is talking, and how late its last value is.

    A tracker that never delivered a value is **offline**: it is not talking.
    """
    if position is None:
        return TrackerPresence(status=TRACKER_STATUS_OFFLINE)

    last_value_at = position.last_delivery_at
    if last_value_at is None:
        return TrackerPresence(position=position, status=TRACKER_STATUS_OFFLINE)

    age = max(int((now - last_value_at).total_seconds()), 0)
    # The threshold is the **limit**: a value that is exactly that late is
    # already late, and the tracker is already offline.
    status = TRACKER_STATUS_ONLINE if age < offline_after_seconds else TRACKER_STATUS_OFFLINE
    return TrackerPresence(
        position=position,
        status=status,
        last_value_at=last_value_at,
        age_seconds=age,
    )
