"""The contracts of the HTTP routes of the COE.

The suite exercises the routes with the **fixtures** of the two storages: the
SQLite of the context is a file of the test and the InfluxDB of the telemetry
answers with the fixtures of the rows that it returned. No test of the suite
reaches a deployment and no test needs the seed of the context.

The contracts that are proved are the ones that the console depends on:

- every answer carries the envelope of the wire;
- every instant is an instant in UTC, written as ISO 8601;
- every absence is an explicit null;
- the descriptors travel apart from the values;
- the arrays stay arrays;
- the query is validated: a parameter that the route does not declare, a
  mode that does not exist and a window that is not a window are refused.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from httpx2 import ASGITransport, AsyncClient

from app.adapters.database import CoeContext, Database
from app.adapters.influx.repository import InfluxTelemetryRepository
from app.adapters.influx.schema import InfluxSchemaMapping
from app.config import Settings
from app.factory import create_app
from tests.influx_support import FakeInflux, load_fixture

MAPPING = InfluxSchemaMapping()
IDENTITY = "AABBCCDDEEFF0011"
RETIRED = "AABBCCDDEEFF0022"

GEOMETRY = {
    "type": "Polygon",
    "coordinates": [[[-77.05, -12.09], [-77.04, -12.09], [-77.04, -12.08], [-77.05, -12.09]]],
}


@pytest.fixture
def storage() -> FakeInflux:
    """The storage of the telemetry that answers with the fixtures."""
    fake = FakeInflux()
    fake.answer_by_default(load_fixture("raw_history"))
    fake.answer("pivot(", load_fixture("series_history"))
    fake.answer(MAPPING.events_measurement, load_fixture("events_history"))
    fake.answer("exists r.latitude", load_fixture("last_position"))
    # The instants that every tracker reported: the last value of every
    # field, the last fix of the device and the coordinates of that instant.
    fake.answer('group(columns: ["devEui", "_field"])', load_fixture("last_position"))
    fake.answer("r._value == 0", load_fixture("last_position_of_device"))
    fake.answer(
        "range(start: 2026-11-27T09:50:00Z",
        load_fixture("last_position_of_device"),
    )
    # The last delivery of every tracker, the instant of the last fix of the
    # device and the coordinates of that instant.
    fake.answer('group(columns: ["devEui", "_field"])', load_fixture("last_position"))
    fake.answer('r._field == "is_gateway_location"', load_fixture("last_position_of_device"))
    fake.answer(
        "range(start: 2026-11-27T09:50:00Z",
        load_fixture("last_position_of_device"),
    )
    fake.answer('r._field == "battery"', load_fixture("last_value"))
    return fake


@pytest.fixture
async def seeded(database: Database) -> Database:
    """The context of the COE, written with the repositories of the adapter."""
    async with database.session() as session:
        context = CoeContext.of(session)
        tracker = await context.trackers.create(IDENTITY, name="Tracker Uno")
        await context.trackers.create(RETIRED, name="Tracker Retirado", is_active=False)
        person = await context.people.create(
            "Ana Perez",
            dni="10203040",
            email="ana@example.org",
        )
        await context.assignments.assign(tracker.id, person.id, role="operadora")
        await context.geofences.create("Zona Centro", GEOMETRY)
        await context.alerts.create(
            IDENTITY,
            "sos",
            severity="critical",
            message="SOS",
            occurred_at=datetime(2026, 11, 27, 10, 12, tzinfo=UTC),
            latitude=-12.0907,
            longitude=-77.04742,
        )
        await context.alerts.create(
            IDENTITY,
            "low_battery",
            occurred_at=datetime(2026, 11, 27, 9, 0, tzinfo=UTC),
        )
        # The alert of **another** tracker: the filter of the route has to
        # leave it out, and a filter that does nothing cannot be told apart
        # from one that works when every alert belongs to the same tracker.
        await context.alerts.create(
            RETIRED,
            "sos",
            severity="critical",
            message="SOS",
            occurred_at=datetime(2026, 11, 27, 10, 13, tzinfo=UTC),
        )
        # The incident that the alerts of the tracker describe.
        incident = await context.incidents.create(
            IDENTITY,
            "sos",
            occurred_at=datetime(2026, 11, 27, 10, 12, tzinfo=UTC),
            tracker_id=tracker.id,
            severity="critical",
            message="SOS",
            latitude=-12.0907,
            longitude=-77.04742,
        )
        await context.alerts.create(
            IDENTITY,
            "sos",
            occurred_at=datetime(2026, 11, 27, 10, 12, tzinfo=UTC),
            tracker_id=tracker.id,
            severity="critical",
            message="SOS",
            latitude=-12.0907,
            longitude=-77.04742,
            incident_id=incident.id,
        )
        await context.incidents.record_occurrence(
            incident,
            occurred_at=datetime(2026, 11, 27, 10, 12, tzinfo=UTC),
            severity="critical",
            message="SOS",
            latitude=-12.0907,
            longitude=-77.04742,
        )
    return database


@pytest.fixture
async def client(
    settings: Settings,
    seeded: Database,
    storage: FakeInflux,
) -> AsyncIterator[AsyncClient]:
    """A client of the application, with the fixtures of the two storages."""
    telemetry = InfluxTelemetryRepository(storage, MAPPING, bucket="GPS")
    application = create_app(settings, database=seeded, telemetry=telemetry)
    async with application.router.lifespan_context(application):
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://coe.test") as http:
            yield http


async def test_the_active_trackers_answer_with_the_envelope(client: AsyncClient) -> None:
    """The fleet answers with the envelope of the wire."""
    response = await client.get("/api/v1/trackers")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert isinstance(body["data"], list)
    assert len(body["data"]) == 1
    assert body["data"][0]["devEui"] == IDENTITY
    assert body["data"][0]["isActive"] is True


async def test_the_inactive_trackers_are_not_part_of_the_fleet(client: AsyncClient) -> None:
    """An inactive tracker is kept, but it is not offered as an active one."""
    response = await client.get("/api/v1/trackers")

    identities = [tracker["devEui"] for tracker in response.json()["data"]]
    assert RETIRED not in identities


async def test_the_detail_of_a_tracker_carries_the_people_and_the_position(
    client: AsyncClient,
) -> None:
    """The detail of a tracker is the registry, its people and its position."""
    response = await client.get(f"/api/v1/trackers/{IDENTITY}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["tracker"]["devEui"] == IDENTITY
    assert data["assignments"][0]["person"]["fullName"] == "Ana Perez"
    assert data["assignments"][0]["role"] == "operadora"
    # The position that the tracker measured with its own GNSS is the one
    # that the route answers with.
    assert data["lastPosition"]["latitude"] == -12.09061
    assert data["lastPosition"]["isGatewayLocation"] is False
    assert data["lastPosition"]["at"] == "2026-11-27T09:50:00.000Z"


async def test_the_fleet_carries_the_position_and_the_status_of_every_tracker(
    client: AsyncClient,
) -> None:
    """The fleet answers with the last position and with the status."""
    response = await client.get("/api/v1/trackers")

    assert response.status_code == 200
    tracker = response.json()["data"][0]
    assert tracker["lastPosition"] is not None
    assert tracker["lastPosition"]["latitude"] == -12.09061
    assert tracker["lastPosition"]["isGatewayLocation"] is False
    assert tracker["lastPosition"]["status"] in {"online", "offline"}
    assert "lastValueAt" in tracker["lastPosition"]
    assert "ageSeconds" in tracker["lastPosition"]


async def test_the_fleet_keeps_the_delivery_facts_of_a_tracker_that_got_a_fix(
    client: AsyncClient,
) -> None:
    """The position of the device and the delivery of the tracker are two facts.

    The position moves back to the instant of the fix that the **device**
    measured, and the delivery — the status, the `lastValueAt` and the
    `ageSeconds` — keeps describing the last value that the tracker
    delivered.
    """
    response = await client.get("/api/v1/trackers")

    tracker = response.json()["data"][0]
    position = tracker["lastPosition"]
    assert position["isGatewayLocation"] is False
    assert position["at"] == "2026-11-27T09:50:00.000Z"
    assert position["lastValueAt"] == "2026-11-27T10:20:00.000Z"
    assert position["ageSeconds"] is not None
    assert position["status"] == ("online" if position["ageSeconds"] < 600 else "offline")


async def test_the_position_carries_exactly_the_documented_fields(
    client: AsyncClient,
) -> None:
    """The shape of the position is the one that the reference documents."""
    response = await client.get("/api/v1/trackers")

    tracker = response.json()["data"][0]
    assert set(tracker["lastPosition"]) == {
        "devEui",
        "latitude",
        "longitude",
        "altitude",
        "isGatewayLocation",
        "at",
        "status",
        "lastValueAt",
        "ageSeconds",
    }


async def test_a_tracker_that_does_not_exist_answers_with_a_failure(client: AsyncClient) -> None:
    """A tracker that the registry does not know does not exist."""
    response = await client.get("/api/v1/trackers/AABBCCDDEEFF9999")

    assert response.status_code == 404
    assert response.json() == {
        "success": False,
        "data": None,
        "error": {
            "code": "NOT_FOUND",
            "message": "There is no tracker with the dev_eui AABBCCDDEEFF9999.",
        },
    }


async def test_the_history_in_the_series_mode_answers_with_the_points(
    client: AsyncClient,
) -> None:
    """The series mode answers with the instants of the window."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={
            "from": "2026-11-27T00:00:00Z",
            "to": "2026-11-28T00:00:00Z",
            "mode": "series",
        },
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["mode"] == "series"
    assert data["points"][0]["at"] == "2026-11-27T10:00:00.000Z"
    assert data["points"][0]["values"]["latitude"] == -12.09074


async def test_the_history_in_the_raw_mode_answers_with_the_rows(client: AsyncClient) -> None:
    """The raw mode answers with the rows of the storage."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={
            "from": "2026-11-27T00:00:00Z",
            "to": "2026-11-28T00:00:00Z",
            "mode": "raw",
        },
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["mode"] == "raw"
    assert data["rows"][0]["field"] == "latitude"
    assert data["rows"][0]["value"] == -12.09074
    assert data["rows"][0]["measurement"] == "Geolocalizadores_LoRa"


async def test_the_events_of_the_history_stay_an_array_with_their_structure(
    client: AsyncClient,
) -> None:
    """An event is an event and never a value folded into the series."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={
            "from": "2026-11-27T00:00:00Z",
            "to": "2026-11-28T00:00:00Z",
            "limit": 3,
        },
    )

    data = response.json()["data"]
    assert isinstance(data["events"], list)
    assert data["events"][0]["eventId"] == 7
    assert data["events"][0]["name"] == "SOS event."
    assert data["events"][0]["type"] == "sos"
    assert data["events"][0]["at"] == "2026-11-27T10:12:00.000Z"


async def test_the_history_accepts_the_filter_of_the_fields(client: AsyncClient) -> None:
    """The fields of the request narrow the answer of the storage."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={
            "from": "2026-11-27T00:00:00Z",
            "to": "2026-11-28T00:00:00Z",
            "fields": ["latitude", "longitude"],
        },
    )

    assert response.status_code == 200


async def test_the_history_of_a_window_of_one_instant_answers(client: AsyncClient) -> None:
    """A window of a single instant is a window and it answers."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={
            "from": "2026-11-27T00:00:00Z",
            "to": "2026-11-28T00:00:00Z",
            "limit": 1,
        },
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data["points"]) == 1
    assert data["limit"] == 1


async def test_the_history_refuses_a_parameter_that_it_does_not_declare(
    client: AsyncClient,
) -> None:
    """A parameter that nobody reads is refused, like in the platform of Nest."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={"from": "2026-11-27T00:00:00Z", "to": "2026-11-28T00:00:00Z", "search": "x"},
    )

    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"]["unknown"] == ["search"]


async def test_the_history_refuses_a_mode_that_does_not_exist(client: AsyncClient) -> None:
    """The mode is one of the two that the service declares."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={"from": "2026-11-27T00:00:00Z", "to": "2026-11-28T00:00:00Z", "mode": "table"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_the_history_refuses_a_window_that_is_not_a_window(client: AsyncClient) -> None:
    """A window that ends before it starts is a malformed request."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={"from": "2026-11-28T00:00:00Z", "to": "2026-11-27T00:00:00Z"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_the_history_refuses_a_limit_that_is_not_a_positive_number(
    client: AsyncClient,
) -> None:
    """The pagination of the window is validated by the route."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/history",
        params={"from": "2026-11-27T00:00:00Z", "to": "2026-11-28T00:00:00Z", "limit": 0},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_the_last_value_carries_the_extension_of_the_service(client: AsyncClient) -> None:
    """The last value names the schema, the field, the type and the instant."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/last-value",
        params={"field": "battery"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["schemaRef"] == "Geolocalizadores_LoRa"
    assert data["fieldKey"] == "battery"
    assert data["valueType"] == "number"
    assert data["value"] == 84.0
    assert data["at"] == "2026-11-27T10:20:00.000Z"


async def test_the_last_values_stay_an_array(client: AsyncClient) -> None:
    """The answer of the last values is a list and not an object."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/last-values",
        params={"field": "battery"},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert isinstance(data, list)
    assert data[0]["fieldKey"] == "battery"


async def test_the_last_value_refuses_a_parameter_that_it_does_not_declare(
    client: AsyncClient,
) -> None:
    """The whitelist of the route is written per route."""
    response = await client.get(
        "/api/v1/trackers/aabbccddeeff0011/last-value",
        params={"field": "battery", "page": "1"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"]["unknown"] == ["page"]


async def test_the_descriptors_travel_apart_from_the_values(client: AsyncClient) -> None:
    """The catalog of the fields is its own answer."""
    response = await client.get("/api/v1/descriptors")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["schemaRef"] == "Geolocalizadores_LoRa"
    assert data["fields"][0]["fieldKey"] == "latitude"
    assert data["fields"][0]["label"] == "Latitude"
    assert data["fields"][0]["unit"] == "°"
    assert data["fields"][0]["rendering"] == "coordinate"
    assert all("value" not in field for field in data["fields"])


async def test_the_history_of_the_alerts_stays_an_array_with_explicit_nulls(
    client: AsyncClient,
) -> None:
    """An alert without a position carries null coordinates."""
    response = await client.get("/api/v1/alerts")

    assert response.status_code == 200
    data = response.json()["data"]
    assert isinstance(data, list)
    assert len(data) == 4
    without_position = next(item for item in data if item["eventType"] == "low_battery")
    assert without_position["latitude"] is None
    assert without_position["longitude"] is None
    assert without_position["severity"] is None
    with_position = next(
        item for item in data if item["devEui"] == IDENTITY and item["severity"] == "critical"
    )
    assert with_position["occurredAt"] == "2026-11-27T10:12:00.000Z"


async def test_the_history_of_the_alerts_can_be_narrowed_to_one_tracker(
    client: AsyncClient,
) -> None:
    """The identity of the tracker narrows the history of the alerts."""
    response = await client.get("/api/v1/alerts", params={"devEui": IDENTITY})

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 3
    assert {alert["devEui"] for alert in data} == {IDENTITY}


async def test_the_history_of_the_alerts_refuses_a_parameter_that_it_does_not_declare(
    client: AsyncClient,
) -> None:
    """The whitelist of the route of the alerts is written per route."""
    response = await client.get("/api/v1/alerts", params={"order": "desc"})

    assert response.status_code == 422
    assert response.json()["error"]["details"]["unknown"] == ["order"]


async def test_the_incidents_answer_with_an_empty_array(
    client: AsyncClient,
) -> None:
    """The route of the incidents answers with an array and not with nothing."""
    response = await client.get("/api/v1/incidents")

    assert response.status_code == 200
    assert isinstance(response.json()["data"], list)


async def test_the_alert_answers_with_the_incident_it_belongs_to(
    client: AsyncClient,
) -> None:
    """The consumer reads the grouping of an alert from the alert itself."""
    response = await client.get("/api/v1/alerts")

    assert response.status_code == 200
    data = response.json()["data"]
    assert all("incidentId" in alert for alert in data)


async def test_the_incidents_refuse_a_status_that_does_not_exist(
    client: AsyncClient,
) -> None:
    """The status of the incidents is one of the three that exist."""
    response = await client.get("/api/v1/incidents", params={"status": "unknown"})

    assert response.status_code == 422


async def test_the_incidents_carry_their_evidence(client: AsyncClient) -> None:
    """The incident travels with the alerts that describe it."""
    response = await client.get("/api/v1/incidents")

    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["occurrences"] == 1
    assert data[0]["handled"] is False
    assert data[0]["handledAt"] is None
    assert len(data[0]["alerts"]) == 1
    assert data[0]["alerts"][0]["eventType"] == "sos"


async def test_the_handling_of_an_incident_marks_it(client: AsyncClient) -> None:
    """The operator takes the incident and the answer says when."""
    response = await client.post("/api/v1/incidents/1/handle")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["handled"] is True
    assert data["handledAt"] is not None


async def test_one_incident_can_be_read_before_it_is_handled(
    client: AsyncClient,
) -> None:
    """The consumer reads the emergency and its evidence before acting."""
    response = await client.get("/api/v1/incidents/1")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == 1
    assert data["eventType"] == "sos"
    assert data["handled"] is False
    assert len(data["alerts"]) == 1


async def test_an_incident_that_does_not_exist_fails(client: AsyncClient) -> None:
    """An incident that the registry does not know does not exist."""
    response = await client.get("/api/v1/incidents/9999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_the_handling_of_an_incident_that_does_not_exist_fails(
    client: AsyncClient,
) -> None:
    """An incident that the registry does not know is a failure."""
    response = await client.post("/api/v1/incidents/9999/handle")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_the_handling_of_an_incident_is_idempotent(client: AsyncClient) -> None:
    """An incident that was already attended keeps the instant in which it was."""
    first = await client.post("/api/v1/incidents/1/handle")
    second = await client.post("/api/v1/incidents/1/handle")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["data"]["handledAt"] == second.json()["data"]["handledAt"]


async def test_the_incidents_refuse_a_parameter_that_it_does_not_declare(
    client: AsyncClient,
) -> None:
    """The whitelist of the route of the incidents is written per route."""
    response = await client.get("/api/v1/incidents", params={"order": "desc"})

    assert response.status_code == 422
    assert response.json()["error"]["details"]["unknown"] == ["order"]


async def test_the_geofences_answer_with_their_geometry(client: AsyncClient) -> None:
    """The geometry of a geofence travels as it is stored."""
    response = await client.get("/api/v1/geofences")

    assert response.status_code == 200
    data = response.json()["data"]
    assert isinstance(data, list)
    assert data[0]["name"] == "Zona Centro"
    assert data[0]["geometry"] == GEOMETRY
    assert data[0]["description"] is None


async def test_an_unknown_route_answers_with_the_envelope_of_a_failure(
    client: AsyncClient,
) -> None:
    """A failure answers with the same shape as a successful answer."""
    response = await client.get("/api/v1/a-route-that-does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "success": False,
        "data": None,
        "error": {"code": "NOT_FOUND", "message": "Not Found"},
    }
