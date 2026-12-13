"""The support of the tests of the adapter of InfluxDB.

The tests of the adapter never reach a deployment: the storage answers with
the fixtures of the rows that it returned, and the tests prove the shape of
the query that was rendered and the values that the mapping produced.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.adapters.influx.models import FluxRow

__all__ = ["FIXTURES", "FakeInflux", "ModeledInflux", "TrackedInstant", "load_fixture"]

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "influx"

# The columns of the storage that carry an instant. The client of InfluxDB
# hands them over as instants and not as text, and so does the fake.
_INSTANT_COLUMNS = ("_time", "_start", "_stop")


def load_fixture(name: str) -> list[dict[str, object]]:
    """The rows of a fixture of the storage."""
    raw = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return [_with_instants(row) for row in raw]


def _with_instants(row: dict[str, object]) -> dict[str, object]:
    """A row whose instants are instants and not text."""
    values = dict(row)
    for column in _INSTANT_COLUMNS:
        value = values.get(column)
        if isinstance(value, str):
            values[column] = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    return values


class FakeInflux:
    """The storage that answers with the fixtures of the test.

    The answers are registered with a **marker**: a piece of the query that
    tells the fake which fixture belongs to it. The marker that is the
    longest wins, so a query that is more specific than another one is
    answered with its own fixture.
    """

    def __init__(self) -> None:
        self.queries: list[str] = []
        self._answers: dict[str, list[dict[str, object]]] = {}
        self._default: list[dict[str, object]] = []

    def answer(self, marker: str, rows: list[dict[str, object]]) -> None:
        """The rows of the answer of a query that carries the marker."""
        self._answers[marker] = rows

    def answer_by_default(self, rows: list[dict[str, object]]) -> None:
        """The rows of the answer of a query that no marker claims."""
        self._default = rows

    async def query(self, flux: str) -> list[FluxRow]:
        """Answers with the fixture that belongs to the query."""
        self.queries.append(flux)
        for marker in sorted(self._answers, key=len, reverse=True):
            if marker in flux:
                return [FluxRow(values=dict(row)) for row in self._answers[marker]]
        return [FluxRow(values=dict(row)) for row in self._default]


@dataclass(frozen=True)
class TrackedInstant:
    """One instant of the telemetry, with the fields that it carried.

    A field that the instant did not carry is absent and not null: the
    deployment writes the flag of the device on rows that carry no
    coordinates, and those rows are instants without a position.
    """

    at: datetime
    latitude: float | None = None
    longitude: float | None = None
    gateway: int | None = None


class ModeledInflux:
    """The storage that answers with the instants that it knows.

    The storage models the **rule** of the deployment and not the text of a
    query: the answer of the query of a complete position is the newest
    instant that carries the two coordinates and the flag that the query
    asks for. A query that does not ask for the coordinates answers with the
    newest instant of the flag, and the test sees the difference.

    The answer of the query of one exact instant is the position of that
    instant, when it carries the two coordinates.
    """

    def __init__(self, instants: tuple[TrackedInstant, ...]) -> None:
        self.instants = instants
        self.queries: list[str] = []

    async def query(self, flux: str) -> list[FluxRow]:
        """Answers with the instants that the query asks for."""
        self.queries.append(flux)
        if 'count(column: "_value")' in flux:
            return self._complete(flux)
        return self._at(flux)

    def _complete(self, flux: str) -> list[FluxRow]:
        """The newest instant that carries a whole position."""
        flag = 1 if "r._value == 1" in flux else 0
        threshold = 3
        marker = "r._value >= "
        if marker in flux:
            threshold = int(flux.split(marker)[1].split(")")[0])
        coordinates = "latitude" in flux and "longitude" in flux

        candidates = [
            instant
            for instant in self.instants
            if instant.gateway == flag and self._count(instant, coordinates) >= threshold
        ]
        if not candidates:
            return []
        newest = max(candidates, key=lambda instant: instant.at)
        return [FluxRow(values={"_time": newest.at, "_value": threshold})]

    @staticmethod
    def _count(instant: TrackedInstant, coordinates: bool) -> int:
        """The values that the instant carries for the fields of the query."""
        count = 0
        if coordinates:
            count += int(instant.latitude is not None)
            count += int(instant.longitude is not None)
        count += int(instant.gateway is not None)
        return count

    def _at(self, flux: str) -> list[FluxRow]:
        """The position of the exact instant that the query asks for."""
        marker = "range(start: "
        start = flux.split(marker)[1].split(",")[0].split(")")[0]
        try:
            instant = datetime.fromisoformat(start.replace("Z", "+00:00"))
        except ValueError:
            return []
        for tracked in self.instants:
            if tracked.at != instant:
                continue
            if tracked.latitude is None or tracked.longitude is None:
                return []
            return [
                FluxRow(
                    values={
                        "_time": tracked.at,
                        "latitude": tracked.latitude,
                        "longitude": tracked.longitude,
                        "is_gateway_location": float(tracked.gateway or 0),
                    }
                )
            ]
        return []
