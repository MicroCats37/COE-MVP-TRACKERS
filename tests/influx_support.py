"""The support of the tests of the adapter of InfluxDB.

The tests of the adapter never reach a deployment: the storage answers with
the fixtures of the rows that it returned, and the tests prove the shape of
the query that was rendered and the values that the mapping produced.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from app.adapters.influx.models import FluxRow

__all__ = ["FIXTURES", "FakeInflux", "load_fixture"]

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
