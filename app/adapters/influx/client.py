"""The client that reads from InfluxDB.

The adapter reaches the storage through a **protocol**: a thing that runs a
query and answers with rows. The client of InfluxDB implements it, and so
does the fake of the tests, so the unit tests of the adapter never need a
deployment to be honest.

The client is **read-only**: it holds the query API of InfluxDB and nothing
else. The service never writes a point, and the client does not even know how
to.
"""

from __future__ import annotations

from typing import Protocol

from influxdb_client.client.influxdb_client_async import InfluxDBClientAsync

from app.adapters.influx.models import FluxRow
from app.config import Settings
from app.errors import UpstreamUnavailableError

__all__ = ["FluxExecutor", "InfluxQueryClient", "create_influx_client"]


class FluxExecutor(Protocol):
    """The thing that runs a query of Flux and answers with rows."""

    async def query(self, flux: str) -> list[FluxRow]:
        """Runs the query and answers with the rows it returned."""
        ...


class InfluxQueryClient:
    """The read-only client of InfluxDB.

    A failure of the storage leaves the client as a failure of the domain: a
    `502` that says that the telemetry could not be read. The message of the
    failure of the client is kept in the details of the answer, with the
    token of the deployment taken out of it: the details of an answer travel
    to the consumer.
    """

    def __init__(self, client: InfluxDBClientAsync, *, token: str | None = None) -> None:
        self._client = client
        self._token = token

    async def query(self, flux: str) -> list[FluxRow]:
        """Runs the query and answers with the rows of the storage."""
        try:
            tables = await self._client.query_api().query(flux)
        except Exception as error:
            raise UpstreamUnavailableError(
                "InfluxDB did not answer the query of the telemetry.",
                details={"error": self._describe(error)},
            ) from error
        return [FluxRow(values=dict(record.values)) for table in tables for record in table.records]

    async def close(self) -> None:
        """Closes the connection of the client."""
        await self._client.close()

    def _describe(self, error: Exception) -> str:
        """The failure of the client, without the secret of the deployment."""
        message = f"{type(error).__name__}: {error}"
        if self._token:
            message = message.replace(self._token, "***")
        return message


def create_influx_client(settings: Settings) -> InfluxDBClientAsync:
    """Builds the client of InfluxDB from the configuration.

    The client is built **inside** the running loop of the process, because
    the asynchronous client of InfluxDB opens its connection right away and
    refuses to be built outside of one.
    """
    return InfluxDBClientAsync(
        url=settings.influx_url,
        token=settings.influx_token.get_secret_value(),
        org=settings.influx_org,
        timeout=int(settings.influx_timeout_seconds * 1000),
    )
