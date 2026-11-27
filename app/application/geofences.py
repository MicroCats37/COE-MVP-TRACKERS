"""The matching of a position against the geofences of the COE.

A geofence carries a **GeoJSON geometry** and a position is inside it when
the geometry contains the point. The matcher reads the geometry exactly as it
is stored: the importer of the KMZ writes the geometry that the file holds
and the matcher reads it with the same shape, so nothing is translated twice.

The coordinates of a GeoJSON travel as `[longitude, latitude]` and the alert
carries the latitude and the longitude **apart**, so the point is built with
the order of the geometry and not with the order of the alert.

The matcher answers with a **yes or a no** and never with a guess: a
geometry that the service does not know does not contain any point, because a
fence that nobody defined cannot hold anybody.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["point_in_geometry", "point_in_ring"]


def point_in_geometry(longitude: float, latitude: float, geometry: Mapping[str, Any]) -> bool:
    """Whether the point is inside the geometry.

    A `Polygon` is its exterior ring and its holes, and a point inside a hole
    is outside of the polygon. A `MultiPolygon` holds the point when one of
    its polygons holds it.
    """
    for polygon in _polygons_of(geometry):
        if not polygon:
            continue
        if not point_in_ring(longitude, latitude, polygon[0]):
            continue
        if any(point_in_ring(longitude, latitude, hole) for hole in polygon[1:]):
            continue
        return True
    return False


def point_in_ring(longitude: float, latitude: float, ring: Sequence[Sequence[float]]) -> bool:
    """Whether the point is inside the ring, by the rule of the crossings.

    The rule counts the times that the ring crosses the ray that leaves the
    point horizontally: an odd number of crossings means that the point is
    inside. The ring needs three points at least, because two of them are a
    line and a line holds nobody.
    """
    count = len(ring)
    if count < 3:
        return False
    inside = False
    previous = count - 1
    for index in range(count):
        x_i, y_i = _coordinate(ring[index])
        x_j, y_j = _coordinate(ring[previous])
        if (y_i > latitude) != (y_j > latitude):
            crossing = (x_j - x_i) * (latitude - y_i) / (y_j - y_i) + x_i
            if longitude < crossing:
                inside = not inside
        previous = index
    return inside


def _polygons_of(geometry: Mapping[str, Any]) -> list[list[Sequence[Sequence[float]]]]:
    """The polygons of the geometry, as the file wrote them."""
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates") or []
    if kind == "Polygon":
        return [list(coordinates)]
    if kind == "MultiPolygon":
        return [list(polygon) for polygon in coordinates]
    return []


def _coordinate(pair: Sequence[float]) -> tuple[float, float]:
    """A pair of the geometry, as a longitude and a latitude."""
    return float(pair[0]), float(pair[1])
