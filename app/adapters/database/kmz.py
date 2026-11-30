"""The importer of the geofences of the KMZ of the deployment.

A **KMZ** is a zip that holds a **KML**: the file of Google Earth that
carries the perimeters of the quebradas of the COE. The importer reads the
archive **in memory** and never writes a single byte of it to the disk, so a
file that carries a path that escapes the archive has nothing to escape to.

Only the geometries that can hold a position are imported: a `Polygon` and a
`MultiPolygon` of polygons. A point, a line and anything the service does not
know are **reported** and not imported: a fence that is a line holds nobody,
and a report that names what was left out is worth more than a silent drop.

The geometry travels as a **GeoJSON geometry** with the coordinates in the
order of the GeoJSON — `[longitude, latitude]` — because the matcher of the
service reads the fences with that shape and nothing is translated twice.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from xml.etree import ElementTree

__all__ = [
    "GeofenceImport",
    "ImportedGeofence",
    "KmzImportError",
    "UnusableGeometry",
    "import_geofences",
    "read_kml_document",
]

# The bounds of the reader. The file of the deployment is small; an archive
# that claims to be bigger than this is refused instead of being read.
MAX_ARCHIVE_ENTRIES = 512
MAX_DOCUMENT_BYTES = 32 * 1024 * 1024

# The elements of a placemark that carry a geometry. Everything else — the
# name, the style, the description — is not a geometry and is not reported.
_GEOMETRY_KINDS = frozenset(
    {
        "GroundOverlay",
        "LineString",
        "LinearRing",
        "Model",
        "MultiGeometry",
        "MultiTrack",
        "Point",
        "Polygon",
        "Track",
    }
)


class KmzImportError(RuntimeError):
    """Raised when the file of the deployment cannot be read."""


# A ring of points, and a polygon with its exterior ring and its holes.
Ring = list[tuple[float, float]]
Polygon = tuple[Ring, list[Ring]]


@dataclass(frozen=True)
class ImportedGeofence:
    """A fence that the file holds, ready to be written."""

    name: str
    geometry: dict[str, Any]


@dataclass(frozen=True)
class UnusableGeometry:
    """A geometry of the file that cannot become a fence."""

    name: str
    kind: str
    reason: str


@dataclass(frozen=True)
class GeofenceImport:
    """What the file of the deployment holds, and what it could not give."""

    geofences: tuple[ImportedGeofence, ...]
    unusable: tuple[UnusableGeometry, ...]
    source: str = ""


def import_geofences(path: Path) -> GeofenceImport:
    """Reads the KMZ or the KML of a path and returns the fences it holds.

    The file is read once and never written. A geometry that cannot hold a
    position is reported in `unusable` with the name of the placemark that
    carries it and the reason it was left out.
    """
    document = read_kml_document(path)
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError as error:
        raise KmzImportError(f"The file {path} does not hold a readable KML document.") from error

    geofences: list[ImportedGeofence] = []
    unusable: list[UnusableGeometry] = []
    taken: set[str] = set()

    for placemark in _placemarks_of(root):
        name = _text_of(placemark, "name") or "<unnamed>"
        polygons, kinds, container = _geometries_of(placemark)

        if not polygons:
            unusable.append(
                UnusableGeometry(
                    name=name,
                    kind=container or ",".join(sorted(kinds)),
                    reason=_reason_of(kinds),
                )
            )
            continue

        geometry = _geometry_of(polygons)
        if geometry is None:
            unusable.append(
                UnusableGeometry(
                    name=name,
                    kind="Polygon",
                    reason="its ring holds fewer than three points.",
                )
            )
            continue
        if name in taken:
            unusable.append(
                UnusableGeometry(
                    name=name,
                    kind="Polygon",
                    reason="another geometry of the file already carries this name.",
                )
            )
            continue
        taken.add(name)
        geofences.append(ImportedGeofence(name=name, geometry=geometry))

    return GeofenceImport(geofences=tuple(geofences), unusable=tuple(unusable), source=path.name)


def read_kml_document(path: Path) -> bytes:
    """Reads the KML document of a KMZ or of a plain KML file.

    The archive is read in memory and only the entry that holds the document
    is opened: nothing is extracted to the disk, so an entry whose name
    escapes the archive is refused instead of being written outside of it.
    """
    suffix = path.suffix.lower()
    if suffix == ".kml":
        return _read_plain(path)
    if suffix != ".kmz":
        raise KmzImportError(f"The file {path} is neither a KMZ nor a KML file.")
    if not path.is_file():
        raise KmzImportError(f"The file {path} does not exist.")

    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise KmzImportError(
                    f"The archive {path} holds more than {MAX_ARCHIVE_ENTRIES} entries."
                )
            entry = _document_entry_of(entries, path)
            with archive.open(entry) as stream:
                document = stream.read(MAX_DOCUMENT_BYTES + 1)
    except zipfile.BadZipFile as error:
        raise KmzImportError(f"The file {path} is not a readable KMZ archive.") from error

    if len(document) > MAX_DOCUMENT_BYTES:
        raise KmzImportError(f"The document of {path} is bigger than {MAX_DOCUMENT_BYTES} bytes.")
    return document


def _read_plain(path: Path) -> bytes:
    """Reads a plain KML file, with the same bound as the archive."""
    if not path.is_file():
        raise KmzImportError(f"The file {path} does not exist.")
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise KmzImportError(f"The file {path} is bigger than {MAX_DOCUMENT_BYTES} bytes.")
    return path.read_bytes()


def _document_entry_of(entries: list[zipfile.ZipInfo], path: Path) -> zipfile.ZipInfo:
    """The entry of the archive that holds the KML document.

    The entry has to be a `.kml` that stays inside the archive: an entry whose
    name escapes it is refused, because a document that writes itself outside
    of the archive is not a document of the deployment.
    """
    candidates: list[zipfile.ZipInfo] = []
    for entry in entries:
        name = entry.filename.replace("\\", "/")
        if not name.lower().endswith(".kml"):
            continue
        parts = PurePosixPath(name).parts
        if PurePosixPath(name).is_absolute() or ".." in parts:
            continue
        candidates.append(entry)

    if not candidates:
        raise KmzImportError(f"The archive {path} holds no KML document inside of it.")
    # The document is the biggest one of the archive: an archive may hold a
    # document and the pictures of it.
    return max(candidates, key=lambda entry: entry.file_size)


def _local(tag: str) -> str:
    """The name of an element, without the namespace of the document."""
    return tag.rsplit("}", 1)[-1]


def _placemarks_of(root: ElementTree.Element) -> list[ElementTree.Element]:
    """The placemarks of the document, in the order they appear."""
    return [element for element in root.iter() if _local(element.tag) == "Placemark"]


def _text_of(element: ElementTree.Element, name: str) -> str:
    """The text of the first child of the element with that name."""
    for child in element:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


def _geometries_of(
    placemark: ElementTree.Element,
) -> tuple[list[Polygon], set[str], str]:
    """The polygons of a placemark, the kinds it holds and its container.

    Every polygon carries its exterior ring and its holes apart. The kinds are
    the geometries that are not fences, and the container is the
    `MultiGeometry` that holds them when the placemark has one.
    """
    polygons: list[Polygon] = []
    kinds: set[str] = set()
    container = ""

    for kind, element in _geometries_of_element(placemark):
        if kind == "MultiGeometry":
            container = container or "MultiGeometry"
            for sub_kind, sub_element in _geometries_of_element(element):
                if sub_kind == "Polygon":
                    polygon = _polygon_of(sub_element)
                    if polygon is not None:
                        polygons.append(polygon)
                    else:
                        kinds.add("Polygon")
                else:
                    kinds.add(sub_kind)
        elif kind == "Polygon":
            polygon = _polygon_of(element)
            if polygon is not None:
                polygons.append(polygon)
            else:
                kinds.add("Polygon")
        else:
            kinds.add(kind)

    return polygons, kinds, container


def _geometries_of_element(element: ElementTree.Element) -> list[tuple[str, ElementTree.Element]]:
    """The children of the element that carry a geometry, with their name."""
    return [(_local(child.tag), child) for child in element if _local(child.tag) in _GEOMETRY_KINDS]


def _polygon_of(polygon: ElementTree.Element) -> Polygon | None:
    """The exterior ring of a polygon and its holes, or nothing.

    A polygon of the KML has one exterior ring and any number of holes. A
    polygon with two exterior rings is not a polygon, and the importer leaves
    it out instead of guessing which one is the real one.
    """
    exterior: Ring = []
    holes: list[Ring] = []
    exteriors = 0

    for kind, boundary in _children_of(polygon):
        if kind not in ("outerBoundaryIs", "innerBoundaryIs"):
            continue
        for ring_kind, ring in _children_of(boundary):
            if ring_kind != "LinearRing":
                continue
            points = _points_of(_text_of(ring, "coordinates"))
            if not points:
                continue
            if kind == "outerBoundaryIs":
                exteriors += 1
                if exteriors == 1:
                    exterior = points
                continue
            holes.append(points)

    if exteriors != 1 or not exterior:
        return None
    return exterior, holes


def _children_of(element: ElementTree.Element) -> list[tuple[str, ElementTree.Element]]:
    """The children of the element, with the name of each one."""
    return [(_local(child.tag), child) for child in element]


def _points_of(text: str) -> list[tuple[float, float]]:
    """The points of a string of coordinates.

    The KML writes the points separated by spaces and the parts of a point
    separated by commas: `longitude,latitude,altitude`. The altitude is not
    part of a fence, and a point that cannot be read is left out.
    """
    points: list[tuple[float, float]] = []
    for chunk in text.split():
        parts = chunk.split(",")
        if len(parts) < 2:
            continue
        try:
            longitude = float(parts[0])
            latitude = float(parts[1])
        except ValueError:
            continue
        points.append((longitude, latitude))
    return points


def _geometry_of(polygons: list[Polygon]) -> dict[str, Any] | None:
    """The GeoJSON geometry of the polygons of a placemark.

    One polygon is a `Polygon` and several are a `MultiPolygon`. A ring that
    holds fewer than three points cannot hold anybody, and the importer
    leaves the whole geometry out instead of writing a fence that matches
    nothing.
    """
    rings: list[list[list[list[float]]]] = []
    for exterior, holes in polygons:
        if len({(round(x, 9), round(y, 9)) for x, y in exterior}) < 3:
            return None
        rings.append([_closed(exterior), *[_closed(hole) for hole in holes]])

    if len(rings) == 1:
        return {"type": "Polygon", "coordinates": rings[0]}
    return {"type": "MultiPolygon", "coordinates": rings}


def _closed(ring: Ring) -> list[list[float]]:
    """The ring with its last point equal to its first one.

    A ring of the GeoJSON is closed: the last point repeats the first one.
    The file of the deployment already closes its rings, and the rule is
    applied anyway so a ring that is not closed still becomes one.
    """
    points = [[longitude, latitude] for longitude, latitude in ring]
    if not points or points[0] == points[-1]:
        return points
    return [*points, points[0]]


def _reason_of(kinds: set[str]) -> str:
    """The reason a geometry of the file was left out."""
    if not kinds:
        return "it carries no geometry at all."
    names = ", ".join(sorted(kinds))
    return f"it holds {names} and no polygon, and only a polygon can hold a position."
