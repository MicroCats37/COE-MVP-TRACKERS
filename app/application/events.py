"""The vocabulary of the events that the trackers of the COE report.

The events of a tracker are the ones that the codec of the device reports:
the movement of the tracker, the shocks it takes, the thresholds of the
environment that it crosses and the SOS that it presses.

The severity of an event is a property of the **meaning** of the event and
not of the context: an SOS is always critical, a shock or a threshold of the
environment is a warning, and the lifecycle of the movement is informative.

Two spellings of the same event are accepted, because the deployment that
writes the telemetry and the model of the platform do not name them the same
way: the deployment of the COE writes `temperature` and `light`, and the
model of the platform writes `temperature_alert` and `light_alert`.
"""

from __future__ import annotations

__all__ = ["ALERT_SEVERITIES", "EVENT_SEVERITY", "is_alert", "severity_of"]

# The severities of the vocabulary of the platform.
SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_CRITICAL = "critical"

# The severities that are an alert: an event of them asks for a reaction.
ALERT_SEVERITIES = frozenset({SEVERITY_WARNING, SEVERITY_CRITICAL})

# The severity of every event that the service knows.
EVENT_SEVERITY: dict[str, str] = {
    "sos": SEVERITY_CRITICAL,
    "shock": SEVERITY_WARNING,
    "temperature": SEVERITY_WARNING,
    "temperature_alert": SEVERITY_WARNING,
    "light": SEVERITY_WARNING,
    "light_alert": SEVERITY_WARNING,
    "positioning_failed": SEVERITY_WARNING,
    "gnss_error": SEVERITY_WARNING,
    "start_moving": SEVERITY_INFO,
    "move_start": SEVERITY_INFO,
    "end_movement": SEVERITY_INFO,
    "move_end": SEVERITY_INFO,
    "motionless": SEVERITY_INFO,
    "press_once": SEVERITY_INFO,
    "button_press": SEVERITY_INFO,
}


def severity_of(event_type: str | None) -> str | None:
    """The severity of an event, or nothing when the service does not know it.

    An event that the vocabulary does not know is not an alert: the service
    does not guess the severity of an event it cannot name.
    """
    if not event_type:
        return None
    return EVENT_SEVERITY.get(event_type.strip().lower())


def is_alert(event_type: str | None) -> bool:
    """Whether the event is an alert that the COE has to register."""
    return severity_of(event_type) in ALERT_SEVERITIES
