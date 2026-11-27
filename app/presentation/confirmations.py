"""The presenter of the refresh of a tracker that travels to the realtime channel.

The refresh is the answer of the service to a confirmation of the persistence:
the **state** of the tracker, as it was read from the storage of the
telemetry.

The rules of the shape are the ones of the rest of the wire:

- the values of the tracker are the **last values** of the storage, with the
  same shape that the HTTP route of the last values answers with;
- the position is the **last known position**, apart and with the instant
  that says how old it is;
- the absence is explicit: a tracker whose position is unknown carries a null
  position and not a marker that nobody measured.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.application.confirmations import TrackerRefresh
from app.instants import iso_instant
from app.presentation.telemetry import LastValueResponse, present_last_value
from app.presentation.trackers import PositionResponse, present_position

__all__ = ["TrackerRefreshResponse", "present_tracker_refresh"]


class TrackerRefreshResponse(BaseModel):
    """The state of a tracker that travels to the clients of the channel."""

    model_config = ConfigDict(populate_by_name=True)

    dev_eui: str = Field(alias="devEui")
    device_name: str | None = Field(default=None, alias="deviceName")
    saved_at: str = Field(alias="savedAt")
    last_values: list[LastValueResponse] = Field(default_factory=list, alias="lastValues")
    last_position: PositionResponse | None = Field(default=None, alias="lastPosition")


def present_tracker_refresh(refresh: TrackerRefresh) -> TrackerRefreshResponse:
    """The state of a tracker, as the clients of the channel read it."""
    return TrackerRefreshResponse(
        dev_eui=refresh.dev_eui,
        device_name=refresh.device_name,
        saved_at=iso_instant(refresh.saved_at) or "",
        last_values=[present_last_value(value) for value in refresh.last_values],
        last_position=(
            present_position(refresh.last_position) if refresh.last_position is not None else None
        ),
    )
