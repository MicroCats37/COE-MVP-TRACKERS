"""The importer of the geofences of the file of the deployment.

The tests read the **real** file of the COE: the shape of the fences that it
writes is the shape the matcher of the service reads, and a fixture that
describes a geometry the file does not hold would prove nothing.

The file lives outside of the service, in the repository of the platform, so
the tests that need it are skipped when it is not there.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

from app.adapters.database.kmz import KmzImportError, import_geofences
from app.application.geofences import point_in_geometry

SERVICE_ROOT = Path(__file__).resolve().parent.parent
REAL_KMZ = SERVICE_ROOT.parent / "backend" / "Quebradas Chosica.kmz"

needs_the_real_file = pytest.mark.skipif(
    not REAL_KMZ.is_file(),
    reason="The KMZ of the deployment is not in the repository.",
)

A_POINT = "<Point><coordinates>-77.0,-12.0,0</coordinates></Point>"

A_POLYGON = (
    "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
    "-76.9,-12.0,0 -76.8,-12.0,0 -76.8,-11.9,0 -76.9,-12.0,0"
    "</coordinates></LinearRing></outerBoundaryIs></Polygon>"
)


def _kml(body: str) -> str:
    """A KML document that holds the placemarks that the test writes."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"{body}</Document></kml>"
    )


def _document(name: str, geometry: str) -> str:
    """A placemark that holds a name and a geometry."""
    return f"<Placemark><name>{name}</name>{geometry}</Placemark>"


def _markers_of(path: Path) -> dict[str, tuple[float, float]]:
    """The points that the file holds, read by the test itself.

    The test reads the file with its own reader on purpose: the assertion
    about a marker that falls inside a perimeter does not lean on the
    importer that it is checking.
    """
    with zipfile.ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("doc.kml"))

    markers: dict[str, tuple[float, float]] = {}
    for placemark in root.iter():
        if not placemark.tag.endswith("Placemark"):
            continue
        name = ""
        position: tuple[float, float] | None = None
        for child in placemark:
            if child.tag.endswith("}name") or child.tag == "name":
                name = (child.text or "").strip()
            if child.tag.endswith("}Point") or child.tag == "Point":
                for coordinate in child:
                    if coordinate.tag.endswith("}coordinates"):
                        longitude, latitude = (coordinate.text or "").split()[0].split(",")[:2]
                        position = (float(longitude), float(latitude))
        if position is not None:
            markers[name] = position
    return markers


@needs_the_real_file
def test_the_real_file_holds_the_polygons_of_the_quebradas() -> None:
    """The file of the deployment holds the perimeters as polygons."""
    imported = import_geofences(REAL_KMZ)

    assert len(imported.geofences) == 22
    assert all(fence.geometry["type"] == "Polygon" for fence in imported.geofences)
    assert [fence.name for fence in imported.geofences] == [
        "Q. Santo Domingo",
        "Alto Perú",
        "Colinas (Ñaña)",
        "La Era (Ñaña)",
        "El Vallecito (La Vizcachera)",
        "Huampani 1",
        "Huampani 2",
        "Chacrasana",
        "Yanacoto",
        "Quirio",
        "Pedregal",
        "LIbertad",
        "Carossio",
        "Corrales",
        "La Ronda",
        "Señor de Los Milagros",
        "Mariscal Castilla",
        "La Cantuta",
        "California",
        "Rio Seco - Huaycoloro",
        "San Alberto",
        "Caraponguillo",
    ]


@needs_the_real_file
def test_the_fences_of_the_real_file_are_the_ones_the_matcher_reads() -> None:
    """The geometry travels as a closed ring of `[longitude, latitude]`."""
    imported = import_geofences(REAL_KMZ)

    for fence in imported.geofences:
        rings = fence.geometry["coordinates"]
        assert len(rings) == 1
        ring = rings[0]
        assert len(ring) >= 4
        # A ring of the GeoJSON is closed.
        assert ring[0] == ring[-1]
        for longitude, latitude in ring:
            assert -77.0 < longitude < -76.6
            assert -12.1 < latitude < -11.7


@needs_the_real_file
def test_the_points_and_the_lines_of_the_real_file_are_reported() -> None:
    """A point and a line cannot hold a position, and they are reported."""
    imported = import_geofences(REAL_KMZ)

    kinds = [item.kind for item in imported.unusable]
    assert kinds.count("Point") == 24
    assert kinds.count("LineString") == 5
    assert kinds.count("MultiGeometry") == 1
    assert len(imported.unusable) == 30
    assert all(item.reason for item in imported.unusable)


@needs_the_real_file
def test_the_report_names_the_geometries_that_were_left_out() -> None:
    """The report says which placemark was left out and why."""
    imported = import_geofences(REAL_KMZ)

    names = {item.name for item in imported.unusable}

    assert "12.- Alto Perú" in names
    assert "Milagros 01" in names
    assert "Ruta sin título" in names


@needs_the_real_file
def test_the_markers_of_the_file_fall_inside_the_perimeters_of_the_file() -> None:
    """The chain holds: the perimeter that the importer writes holds the marker.

    The file carries a point for every quebrada it draws, and that point
    falls inside the perimeter of the same quebrada. The geometry the
    importer writes is the geometry the matcher of the service reads, so the
    marker falls inside the fence of the registry too.
    """
    imported = import_geofences(REAL_KMZ)
    fences = {fence.name: fence.geometry for fence in imported.geofences}
    markers = _markers_of(REAL_KMZ)

    for marker, fence in (
        ("07.- Chacrasana", "Chacrasana"),
        ("06.- Yanacoto", "Yanacoto"),
        ("05.- Quirio", "Quirio"),
        ("04.- Pedregal", "Pedregal"),
        ("03.- Libertad", "LIbertad"),
        ("02.- Carossio", "Carossio"),
        ("01.- Corrales", "Corrales"),
        ("17.- La Ronda", "La Ronda"),
        ("18.- Señor de Los Milagros", "Señor de Los Milagros"),
        ("19.- Mariscal Castilla", "Mariscal Castilla"),
        ("23.- California", "California"),
    ):
        longitude, latitude = markers[marker]
        assert point_in_geometry(longitude, latitude, fences[fence]) is True


@needs_the_real_file
def test_a_point_far_away_is_inside_no_perimeter_of_the_file() -> None:
    """A point outside of the quebradas is outside of every fence."""
    imported = import_geofences(REAL_KMZ)

    for fence in imported.geofences:
        assert point_in_geometry(-77.05, -12.10, fence.geometry) is False


def test_a_plain_kml_file_is_read_as_well(tmp_path: Path) -> None:
    """The importer reads a KML that is not inside of an archive."""
    path = tmp_path / "quebradas.kml"
    path.write_text(
        _kml(_document("Chacrasana", A_POLYGON) + _document("A marker", A_POINT)),
        encoding="utf-8",
    )

    imported = import_geofences(path)

    assert [fence.name for fence in imported.geofences] == ["Chacrasana"]
    assert [item.kind for item in imported.unusable] == ["Point"]


def test_two_polygons_of_one_placemark_become_a_multipolygon(tmp_path: Path) -> None:
    """A placemark with two perimeters is a `MultiPolygon`."""
    path = tmp_path / "quebradas.kml"
    path.write_text(
        _kml(_document("A quebrada", A_POLYGON + A_POLYGON)),
        encoding="utf-8",
    )

    imported = import_geofences(path)

    assert len(imported.geofences) == 1
    assert imported.geofences[0].geometry["type"] == "MultiPolygon"
    assert len(imported.geofences[0].geometry["coordinates"]) == 2


def test_a_ring_of_two_points_is_refused(tmp_path: Path) -> None:
    """A perimeter of two points holds nobody, and it is not written."""
    path = tmp_path / "quebradas.kml"
    path.write_text(
        _kml(
            _document(
                "A quebrada",
                "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
                "-76.9,-12.0,0 -76.8,-12.0,0"
                "</coordinates></LinearRing></outerBoundaryIs></Polygon>",
            )
        ),
        encoding="utf-8",
    )

    imported = import_geofences(path)

    assert imported.geofences == ()
    assert [item.kind for item in imported.unusable] == ["Polygon"]


def test_the_archive_is_never_written_to_the_disk(tmp_path: Path) -> None:
    """An entry that escapes the archive is refused and writes nothing.

    The importer reads the archive in memory, so an entry whose name leaves
    the archive has nothing to leave: the file is refused and nothing is
    written next to the archive.
    """
    path = tmp_path / "escaped.kmz"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("../escaped.kml", _kml(_document("Chacrasana", A_POLYGON)))
    outside = tmp_path.parent / "escaped.kml"

    with pytest.raises(KmzImportError):
        import_geofences(path)

    assert not outside.exists()


def test_an_archive_that_is_not_an_archive_is_refused(tmp_path: Path) -> None:
    """A file that is not a KMZ is refused with a message that says why."""
    path = tmp_path / "broken.kmz"
    path.write_text("this is not an archive", encoding="utf-8")

    with pytest.raises(KmzImportError):
        import_geofences(path)


def test_a_file_that_is_neither_a_kmz_nor_a_kml_is_refused(tmp_path: Path) -> None:
    """A file of another kind is refused before it is read."""
    path = tmp_path / "perimeters.zip"
    path.write_text("whatever", encoding="utf-8")

    with pytest.raises(KmzImportError):
        import_geofences(path)
