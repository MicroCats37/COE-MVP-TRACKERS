"""The client that reads from InfluxDB.

The client is the only place that knows the tables of the client of InfluxDB:
the rest of the adapter reads rows. The suite proves the translation and the
way a failure of the storage leaves the adapter.
"""

from __future__ import annotations

import pytest
from influxdb_client.client.flux_table import FluxColumn, FluxRecord, FluxTable

from app.adapters.influx.client import InfluxQueryClient
from app.errors import UpstreamUnavailableError


def _table(*rows: dict[str, object]) -> FluxTable:
    """A table of the client of InfluxDB with the rows it answered with."""
    table = FluxTable()
    for index, label in enumerate(rows[0]):
        table.columns.append(
            FluxColumn(index=index, label=label, data_type="string", group=False, default_value="")
        )
    for row in rows:
        table.records.append(FluxRecord(table, dict(row)))
    return table


class _StubClient:
    """The client of InfluxDB that answers with the tables of the test."""

    def __init__(self, tables: list[FluxTable]) -> None:
        self._tables = tables

    def query_api(self) -> _StubClient:
        return self

    async def query(self, flux: str) -> list[FluxTable]:
        return self._tables

    async def close(self) -> None:
        return None


class _FailingClient:
    """The client of InfluxDB that does not answer."""

    def query_api(self) -> _FailingClient:
        return self

    async def query(self, flux: str) -> list[FluxTable]:
        raise RuntimeError("the token a-token-of-a-test was refused")

    async def close(self) -> None:
        return None


async def test_the_client_answers_with_the_rows_of_the_tables() -> None:
    """The tables of the storage become rows of the adapter."""
    client = InfluxQueryClient(
        _StubClient([_table({"_time": "2026-11-27T10:00:00Z", "_field": "battery"})])
    )

    rows = await client.query('from(bucket: "GPS")')

    assert len(rows) == 1
    assert rows[0].values["_field"] == "battery"


async def test_a_failure_of_the_storage_is_a_failure_of_the_domain() -> None:
    """A storage that does not answer is a `502` and not a traceback."""
    client = InfluxQueryClient(_FailingClient())

    with pytest.raises(UpstreamUnavailableError) as failure:
        await client.query('from(bucket: "GPS")')

    assert failure.value.status_code == 502
    assert failure.value.code == "UPSTREAM_UNAVAILABLE"


async def test_the_token_of_the_deployment_never_reaches_the_answer() -> None:
    """The details of the answer do not carry the secret of the deployment."""
    client = InfluxQueryClient(_FailingClient(), token="a-token-of-a-test")

    with pytest.raises(UpstreamUnavailableError) as failure:
        await client.query('from(bucket: "GPS")')

    assert "a-token-of-a-test" not in str(failure.value.details)
