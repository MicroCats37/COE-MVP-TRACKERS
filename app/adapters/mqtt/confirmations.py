"""The confirmations of the persistence of Node-RED: the payload and the topic.

Node-RED persists the telemetry in InfluxDB and publishes, on the topic of
the tracker, a confirmation of what it persisted. The confirmation is the
**promise** that the data is in the storage; it is not the data itself.

Two rules of the reading:

- the confirmation is **refused** when it does not describe a persistence
  that succeeded: a message of another kind, a failed persistence, a payload
  that is not a JSON document or one that carries no identity;
- the identity of the **topic** and the identity of the **payload** have to
  agree. A message that claims one tracker on the topic of another one is a
  message that nobody sent.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.identities import normalize_dev_eui

__all__ = [
    "CONFIRMATION_EVENT",
    "CONFIRMATION_STATUS_SUCCESS",
    "Confirmation",
    "InvalidConfirmation",
    "dev_eui_of_topic",
    "parse_confirmation",
]

# The kind of message that confirms a persistence.
CONFIRMATION_EVENT = "data_saved"

# The status of a persistence that succeeded.
CONFIRMATION_STATUS_SUCCESS = "success"


class InvalidConfirmation(ValueError):
    """Raised when a message is not a confirmation that the service accepts."""


@dataclass(frozen=True)
class Confirmation:
    """The confirmation of a persistence, as it was read.

    The `measurements` are the **names** of the measurements that were saved.
    They are never the values of the telemetry: the values are read from
    InfluxDB, where Node-RED wrote them, and a confirmation never replaces a
    read of the storage.
    """

    dev_eui: str
    saved_at: datetime
    device_name: str | None = None
    measurements: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)


def parse_confirmation(payload: bytes | str) -> Confirmation:
    """Reads the payload of a confirmation.

    A payload that is not a confirmation raises `InvalidConfirmation`: the
    caller ignores the message and the service does not fail because a
    deployment published something that it does not own.
    """
    text = payload.decode("utf-8") if isinstance(payload, bytes) else payload
    try:
        document = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise InvalidConfirmation(
            "the payload of the confirmation is not a JSON document"
        ) from error
    if not isinstance(document, dict):
        raise InvalidConfirmation("the payload of the confirmation is not an object")

    event = document.get("event")
    if event != CONFIRMATION_EVENT:
        raise InvalidConfirmation(f"the message is not a confirmation of a persistence: {event!r}")

    status = document.get("status")
    if status != CONFIRMATION_STATUS_SUCCESS:
        raise InvalidConfirmation(f"the persistence did not succeed: {status!r}")

    dev_eui = document.get("devEui")
    if not isinstance(dev_eui, str) or not dev_eui.strip():
        raise InvalidConfirmation("the confirmation carries no devEui")

    # Node-RED currently publishes snake_case while the documented wire
    # contract uses camelCase. Accept both so a saved telemetry point reaches
    # the realtime channel during the migration.
    saved_at = _instant_of(document.get("savedAt")) or _instant_of(document.get("saved_at"))
    if saved_at is None:
        raise InvalidConfirmation("the confirmation carries no instant of the persistence")

    device_name = document.get("deviceName")
    if device_name is not None and not isinstance(device_name, str):
        raise InvalidConfirmation("the name of the device of the confirmation is not a text")

    return Confirmation(
        dev_eui=normalize_dev_eui(dev_eui),
        saved_at=saved_at,
        device_name=device_name,
        measurements=_measurements_of(document.get("measurements")),
        raw=document,
    )


def dev_eui_of_topic(topic: str, topic_filter: str) -> str | None:
    """The identity that the topic carries, or nothing.

    The identity is the level of the topic that the filter of the service
    declares as a wildcard. A topic that does not match the filter, a filter
    that carries no wildcard and a filter that carries more than one are
    refused: the identity of a tracker is read from one place and not from
    two.
    """
    levels = topic.split("/")
    filters = topic_filter.split("/")
    if len(levels) != len(filters):
        return None

    identity: str | None = None
    for level, wanted in zip(levels, filters, strict=True):
        if wanted == "+":
            if identity is not None:
                return None
            identity = level
            continue
        if level != wanted:
            return None

    if identity is None or not identity.strip():
        return None
    return normalize_dev_eui(identity)


def _instant_of(value: object) -> datetime | None:
    """The instant of a confirmation, aware and in UTC."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        instant = datetime.fromisoformat(text)
    except ValueError:
        return None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(UTC)


def _measurements_of(value: object) -> tuple[str, ...]:
    """The names of the measurements that the confirmation carries."""
    if value is None:
        return ()
    if isinstance(value, dict):
        return tuple(str(key) for key in value)
    if isinstance(value, list):
        return tuple(str(item) for item in value)
    raise InvalidConfirmation("the measurements of the confirmation are not a list")
