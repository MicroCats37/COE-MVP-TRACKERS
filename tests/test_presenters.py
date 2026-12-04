"""The presenters of the wire.

The suite proves the four rules that the consumer of the API depends on:

- every instant is an instant in UTC, written as ISO 8601;
- every absence is an explicit null and never an invented value;
- the descriptors travel apart from the values;
- the events keep their structure and they stay an array.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from app.adapters.database.models import AlertEvent, Geofence, Person, Tracker, TrackerAssignment
from app.adapters.influx.models import (
    HistoryResult,
    LastValue,
    TelemetryEvent,
    TelemetryPoint,
    TelemetryRow,
    TrackerPosition,
)
from app.adapters.influx.schema import InfluxSchemaMapping
from app.application.descriptors import build_descriptors
from app.application.trackers import (
    TRACKER_STATUS_ONLINE,
    TrackerPresence,
)
from app.instants import iso_instant
from app.presentation.alerts import present_alert, present_geofence
from app.presentation.descriptors import present_descriptors
from app.presentation.telemetry import present_history, present_last_value
from app.presentation.trackers import (
    present_assignment,
    present_person,
    present_position,
    present_tracker,
)

MAPPING = InfluxSchemaMapping()
AT = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)


def _tracker(**overrides: object) -> Tracker:
    """A tracker of the registry."""
    values: dict[str, object] = {
        "id": 1,
        "dev_eui": "AABBCCDDEEFF0011",
        "name": "Tracker Uno",
        "is_active": True,
        "created_at": AT,
        "updated_at": AT,
    }
    values.update(overrides)
    return Tracker(**values)  # type: ignore[arg-type]


def test_an_instant_is_written_in_utc_with_the_zone_of_the_utc() -> None:
    """The instant of the wire is the one of the platform of Nest."""
    assert iso_instant(AT) == "2026-11-27T10:00:00.000Z"


def test_an_instant_of_another_zone_is_translated_to_utc() -> None:
    """A consumer that reads an instant reads always the same zone."""
    assert iso_instant(AT.astimezone(timezone(timedelta(hours=-5)))) == "2026-11-27T10:00:00.000Z"


def test_an_absent_instant_is_a_null_and_not_a_text() -> None:
    """The absence of an instant is explicit."""
    assert iso_instant(None) is None


def test_a_tracker_without_a_name_carries_a_null_name() -> None:
    """The name that the registry does not hold is a null."""
    presented = present_tracker(_tracker(name=None))

    assert presented.name is None
    assert presented.dev_eui == "AABBCCDDEEFF0011"
    assert presented.is_active is True
    assert presented.created_at == "2026-11-27T10:00:00.000Z"


def test_a_person_without_a_contact_carries_null_contacts() -> None:
    """The contacts that the registry does not hold are nulls."""
    person = Person(id=1, full_name="Ana", email=None, phone=None)

    presented = present_person(person)

    assert presented.full_name == "Ana"
    assert presented.email is None
    assert presented.phone is None


def test_an_assignment_without_a_person_carries_a_null_person() -> None:
    """The assignment travels even when the registry lost the person."""
    assignment = TrackerAssignment(
        id=1,
        tracker_id=1,
        person_id=7,
        role=None,
        assigned_at=AT,
        unassigned_at=None,
    )

    presented = present_assignment(assignment, None)

    assert presented.person is None
    assert presented.role is None
    assert presented.unassigned_at is None
    assert presented.assigned_at == "2026-11-27T10:00:00.000Z"


def test_the_history_of_the_series_answers_with_the_instants_and_the_events() -> None:
    """The series mode answers with the points of the window."""
    result = HistoryResult(
        mode="series",
        points=(TelemetryPoint(at=AT, values={"latitude": -12.09}),),
        events=(
            TelemetryEvent(
                at=AT, event_id=7, name="SOS event.", type="sos", values={"battery": 84.0}
            ),
        ),
        limit=10,
        offset=0,
    )

    presented = present_history(result)

    assert presented.mode == "series"
    assert presented.points[0].at == "2026-11-27T10:00:00.000Z"
    assert presented.points[0].values == {"latitude": -12.09}


def test_the_history_of_the_raw_mode_answers_with_the_rows_of_the_storage() -> None:
    """The raw mode answers with the rows and not with the points."""
    result = HistoryResult(
        mode="raw",
        points=(TelemetryPoint(at=AT, values={"latitude": -12.09}),),
        events=(),
        rows=(
            TelemetryRow(
                at=AT,
                measurement="Geolocalizadores_LoRa",
                field="latitude",
                value=-12.09,
                tags={"devEui": "aabbccddeeff0011"},
            ),
        ),
        limit=10,
        offset=5,
    )

    presented = present_history(result)

    assert presented.mode == "raw"
    assert presented.rows[0].field == "latitude"
    assert presented.rows[0].value == -12.09
    assert presented.offset == 5


def test_the_events_of_the_history_keep_their_structure_and_stay_an_array() -> None:
    """An event is an event and never a value folded into the series."""
    result = HistoryResult(
        mode="series",
        points=(),
        events=(
            TelemetryEvent(
                at=AT, event_id=7, name="SOS event.", type="sos", values={"battery": 84.0}
            ),
            TelemetryEvent(at=AT, event_id=8, name="Press once event.", type="press_once"),
        ),
        limit=10,
        offset=0,
    )

    presented = present_history(result)

    assert len(presented.events) == 2
    assert presented.events[0].event_id == 7
    assert presented.events[0].name == "SOS event."
    assert presented.events[0].type == "sos"
    assert presented.events[1].event_id == 8


def test_the_last_value_carries_the_extension_of_the_service() -> None:
    """The last value names the schema, the field, the type and the instant."""
    value = LastValue(
        schema_ref="Geolocalizadores_LoRa",
        field_key="battery",
        value_type="number",
        value=84.0,
        at=AT,
    )

    presented = present_last_value(value)

    assert presented.schema_ref == "Geolocalizadores_LoRa"
    assert presented.field_key == "battery"
    assert presented.value_type == "number"
    assert presented.value == 84.0
    assert presented.at == "2026-11-27T10:00:00.000Z"


def test_a_field_that_was_never_measured_answers_with_a_null_value_and_a_null_instant() -> None:
    """The last value of a field that does not exist is not invented."""
    value = LastValue(schema_ref="Geolocalizadores_LoRa", field_key="snr")

    presented = present_last_value(value)

    assert presented.value is None
    assert presented.at is None
    assert presented.value_type == "null"


def test_the_descriptors_carry_the_label_and_the_unit_of_every_field() -> None:
    """The catalog describes the fields of the schema of the deployment."""
    presented = present_descriptors(build_descriptors(MAPPING))

    assert presented.schema_ref == "Geolocalizadores_LoRa"
    assert presented.fields[0].field_key == "latitude"
    assert presented.fields[0].label == "Latitude"
    assert presented.fields[0].unit == "°"
    assert presented.fields[0].value_type == "number"


def test_the_descriptors_of_the_deployment_carry_the_names_it_writes() -> None:
    """The catalog names the fields that the deployment really writes."""
    mapping = InfluxSchemaMapping(latitude_field="lat", battery_field="batt")

    presented = present_descriptors(build_descriptors(mapping))

    assert presented.fields[0].field_key == "lat"
    assert presented.fields[3].field_key == "batt"


def test_an_alert_without_a_position_carries_null_coordinates() -> None:
    """An alert that has no position says so."""
    alert = AlertEvent(
        id=1,
        tracker_id=1,
        dev_eui="AABBCCDDEEFF0011",
        event_type="low_battery",
        severity=None,
        message=None,
        occurred_at=AT,
        latitude=None,
        longitude=None,
        geofence_id=None,
        data=None,
    )

    presented = present_alert(alert)

    assert presented.latitude is None
    assert presented.longitude is None
    assert presented.severity is None
    assert presented.message is None
    assert presented.data is None
    assert presented.occurred_at == "2026-11-27T10:00:00.000Z"


def test_a_geofence_carries_the_geometry_it_holds() -> None:
    """The geometry of a geofence travels as it is stored."""
    geometry = {
        "type": "Polygon",
        "coordinates": [[[-77.05, -12.09], [-77.04, -12.09], [-77.04, -12.08], [-77.05, -12.09]]],
    }
    geofence = Geofence(
        id=1,
        name="Zona Centro",
        description=None,
        geometry=geometry,
        created_at=AT,
        updated_at=AT,
    )

    presented = present_geofence(geofence)

    assert presented.geometry == geometry
    assert presented.description is None


def test_the_last_position_carries_the_two_coordinates_and_the_instant() -> None:
    """The position of the detail of a tracker is the last one measured."""
    position = TrackerPosition(
        dev_eui="aabbccddeeff0011",
        latitude=-12.09066,
        longitude=-77.0474,
        altitude=2470.5,
        is_gateway_location=True,
        at=AT,
    )
    presence = TrackerPresence(
        position=position,
        status=TRACKER_STATUS_ONLINE,
        last_value_at=AT,
        age_seconds=12,
    )

    presented = present_position(position, presence=presence)

    assert presented is not None
    assert presented.latitude == -12.09066
    assert presented.longitude == -77.0474
    assert presented.is_gateway_location is True
    assert presented.at == "2026-11-27T10:00:00.000Z"
    assert presented.status == TRACKER_STATUS_ONLINE
    assert presented.last_value_at == "2026-11-27T10:00:00.000Z"
    assert presented.age_seconds == 12


def test_a_tracker_without_a_position_has_no_position() -> None:
    """A tracker that never reported a position has none."""
    assert present_position(None) is None
