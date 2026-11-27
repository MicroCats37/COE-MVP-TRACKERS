"""The matching of a position against the geofences of the COE.

The suite describes the geometries with the shape that the importer of the
KMZ writes — a GeoJSON geometry, stored as it is — and it proves the two
rules that the console depends on: a point inside a fence is matched and a
point outside of every fence is not.

The coordinates of a GeoJSON travel as `[longitude, latitude]`, and the
suite proves it: the point with the coordinates swapped is not inside.
"""

from __future__ import annotations

from app.application.geofences import point_in_geometry

# The fence of the centre: a rectangle of ten minutes of longitude.
ZONA_CENTRO = {
    "type": "Polygon",
    "coordinates": [
        [
            [-77.10, -12.10],
            [-77.00, -12.10],
            [-77.00, -12.00],
            [-77.10, -12.00],
            [-77.10, -12.10],
        ]
    ],
}

# The same fence with a courtyard in the middle of it.
ZONA_CON_PATIO = {
    "type": "Polygon",
    "coordinates": [
        [
            [-77.10, -12.10],
            [-77.00, -12.10],
            [-77.00, -12.00],
            [-77.10, -12.00],
            [-77.10, -12.10],
        ],
        [
            [-77.08, -12.08],
            [-77.02, -12.08],
            [-77.02, -12.02],
            [-77.08, -12.02],
            [-77.08, -12.08],
        ],
    ],
}

# Two fences that are far away from each other.
DOS_ZONAS = {
    "type": "MultiPolygon",
    "coordinates": [
        ZONA_CENTRO["coordinates"],
        [
            [
                [-70.02, -10.02],
                [-70.00, -10.02],
                [-70.00, -10.00],
                [-70.02, -10.00],
                [-70.02, -10.02],
            ]
        ],
    ],
}


def test_a_point_inside_the_polygon_is_matched() -> None:
    """A point in the middle of the fence is in the fence."""
    assert point_in_geometry(-77.05, -12.05, ZONA_CENTRO) is True


def test_a_point_outside_the_polygon_is_not_matched() -> None:
    """A point that the fence does not hold is not in the fence."""
    assert point_in_geometry(-77.50, -12.05, ZONA_CENTRO) is False
    assert point_in_geometry(-77.05, -12.50, ZONA_CENTRO) is False


def test_a_point_inside_the_courtyard_is_not_matched() -> None:
    """A hole of the polygon is outside of the polygon."""
    assert point_in_geometry(-77.05, -12.05, ZONA_CON_PATIO) is False


def test_a_point_outside_the_courtyard_is_matched() -> None:
    """The fence holds everything but its courtyard."""
    assert point_in_geometry(-77.09, -12.09, ZONA_CON_PATIO) is True


def test_a_point_of_the_second_polygon_of_a_multipolygon_is_matched() -> None:
    """A multipolygon holds the point when one of its polygons holds it."""
    assert point_in_geometry(-70.01, -10.01, DOS_ZONAS) is True


def test_a_point_outside_of_every_polygon_is_not_matched() -> None:
    """A multipolygon holds nobody when none of its polygons does."""
    assert point_in_geometry(-73.0, -5.0, DOS_ZONAS) is False


def test_a_geometry_that_the_service_does_not_know_holds_nobody() -> None:
    """A fence that nobody defined cannot hold anybody."""
    assert point_in_geometry(-77.05, -12.05, {"type": "Point", "coordinates": []}) is False
    assert point_in_geometry(-77.05, -12.05, {}) is False


def test_the_coordinates_are_read_as_a_longitude_and_a_latitude() -> None:
    """The order of the geometry is the order of the file, not the alert's."""
    assert point_in_geometry(-12.05, -77.05, ZONA_CENTRO) is False


def test_a_ring_of_two_points_holds_nobody() -> None:
    """Two points are a line, and a line holds nobody."""
    line = {"type": "Polygon", "coordinates": [[[-77.10, -12.10], [-77.00, -12.10]]]}
    assert point_in_geometry(-77.05, -12.05, line) is False
