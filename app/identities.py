"""The identity of a tracker, in the shape that the service stores it.

The identity of a tracker is its `devEui`: it is hexadecimal, so it is the
same identity whatever the case it arrives in and whatever the separators it
carries. Normalizing it **once**, at the boundary of the service, is what
makes the uniqueness of the identity a real one: two trackers that report the
same EUI with a different case or with a different format are one tracker and
not two.

The module lives at the root of the package because the identity is not the
property of a storage: the registry of the database, the telemetry of InfluxDB
and the confirmations of MQTT all have to agree on it.
"""

from __future__ import annotations

__all__ = ["normalize_dev_eui"]


def normalize_dev_eui(value: str) -> str:
    """Turns the identity of a tracker into the shape it is stored with.

    The separators of the identity — the dashes and the colons of the format
    that the console shows — are removed and the identity is folded to upper
    case. An identity that holds nothing else is returned as it is: the
    emptiness is refused by the caller that needs a real tracker, and not
    here.
    """
    cleaned = value.strip().upper().replace("-", "").replace(":", "")
    return cleaned
