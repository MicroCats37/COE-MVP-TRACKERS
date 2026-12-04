"""The presence of the trackers: the status of the fleet.

The suite proves the contracts that the console depends on:

- a tracker that delivered a value recently is **online** and one whose last
  value is late is **offline**;
- the status is measured against the last value that the tracker delivered
  and not against the instant of the position: the position that the tracker
  measured with its own GNSS can be days old while it keeps talking;
- a tracker that never delivered a value is **offline**.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.influx.models import TrackerPosition
from app.application.trackers import (
    TRACKER_STATUS_OFFLINE,
    TRACKER_STATUS_ONLINE,
    tracker_presence,
)

NOW = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)

# The seconds after which a tracker that stopped talking is offline.
OFFLINE_AFTER = 600


def _position(last_delivery_at: datetime | None) -> TrackerPosition:
    return TrackerPosition(
        dev_eui="aabbccddeeff0011",
        latitude=-12.09066,
        longitude=-77.0474,
        at=datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        last_delivery_at=last_delivery_at,
    )


def test_a_tracker_that_just_delivered_is_online() -> None:
    """A value that arrived a minute ago means that the tracker is talking."""
    presence = tracker_presence(
        _position(NOW - timedelta(minutes=1)),
        now=NOW,
        offline_after_seconds=OFFLINE_AFTER,
    )

    assert presence.status == TRACKER_STATUS_ONLINE
    assert presence.age_seconds == 60


def test_a_tracker_that_stopped_is_offline() -> None:
    """A value that is ten minutes late means that the tracker stopped."""
    presence = tracker_presence(
        _position(NOW - timedelta(minutes=10)),
        now=NOW,
        offline_after_seconds=OFFLINE_AFTER,
    )

    assert presence.status == TRACKER_STATUS_OFFLINE
    assert presence.age_seconds == 600


def test_a_tracker_that_never_delivered_is_offline() -> None:
    """A tracker that never spoke is not talking."""
    presence = tracker_presence(
        _position(None),
        now=NOW,
        offline_after_seconds=OFFLINE_AFTER,
    )

    assert presence.status == TRACKER_STATUS_OFFLINE
    assert presence.age_seconds is None


def test_a_tracker_without_a_position_has_no_presence() -> None:
    """A tracker that never reported a position has none."""
    presence = tracker_presence(
        None,
        now=NOW,
        offline_after_seconds=OFFLINE_AFTER,
    )

    assert presence.position is None
    assert presence.status == TRACKER_STATUS_OFFLINE


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (0, TRACKER_STATUS_ONLINE),
        (599, TRACKER_STATUS_ONLINE),
        (600, TRACKER_STATUS_OFFLINE),
        (601, TRACKER_STATUS_OFFLINE),
        (3600, TRACKER_STATUS_OFFLINE),
    ],
)
def test_the_threshold_decides_the_status(age: int, expected: str) -> None:
    """The threshold of the configuration is the one that decides."""
    presence = tracker_presence(
        _position(NOW - timedelta(seconds=age)),
        now=NOW,
        offline_after_seconds=OFFLINE_AFTER,
    )

    assert presence.status == expected
