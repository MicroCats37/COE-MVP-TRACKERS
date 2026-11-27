"""The catalog of the telemetry of the deployment.

The catalog describes the **fields** that the deployment writes: the key of
the field, the type of its value, the label that a console shows and the unit
that the value is read in.

The catalog lives apart from the values on purpose: a consumer reads it once
per schema of the deployment, and it never finds a label inside a point of a
history. A field that the catalog does not know is still a field of the
telemetry — it is read, it travels in the history and it travels in the last
value — it simply has no label of its own.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.adapters.influx.models import VALUE_TYPE_BOOLEAN, VALUE_TYPE_NUMBER
from app.adapters.influx.schema import InfluxSchemaMapping

__all__ = [
    "RENDERING_COORDINATE",
    "RENDERING_FLAG",
    "RENDERING_NUMBER",
    "FieldDescriptor",
    "TelemetryDescriptors",
    "build_descriptors",
]

# The three ways a console renders a value of the telemetry.
RENDERING_COORDINATE = "coordinate"
RENDERING_NUMBER = "number"
RENDERING_FLAG = "flag"


@dataclass(frozen=True)
class FieldDescriptor:
    """The descriptor of one field of the schema of the telemetry."""

    field_key: str
    value_type: str
    label: str
    unit: str | None = None
    rendering: str | None = None


@dataclass(frozen=True)
class TelemetryDescriptors:
    """The catalog of the fields of the schema of the telemetry.

    The `schema_ref` is the name of the measurement that holds the values: it
    is the reference of the schema, exactly like the reference that the last
    value carries.
    """

    schema_ref: str
    fields: tuple[FieldDescriptor, ...] = ()


def build_descriptors(mapping: InfluxSchemaMapping) -> TelemetryDescriptors:
    """The catalog of the fields of the telemetry of the deployment.

    The keys of the fields come from the mapping of the deployment, so the
    catalog describes the fields that the deployment **really** writes and not
    the names that the service assumes.
    """
    return TelemetryDescriptors(
        schema_ref=mapping.telemetry_measurement,
        fields=(
            FieldDescriptor(
                field_key=mapping.latitude_field,
                value_type=VALUE_TYPE_NUMBER,
                label="Latitude",
                unit="°",
                rendering=RENDERING_COORDINATE,
            ),
            FieldDescriptor(
                field_key=mapping.longitude_field,
                value_type=VALUE_TYPE_NUMBER,
                label="Longitude",
                unit="°",
                rendering=RENDERING_COORDINATE,
            ),
            FieldDescriptor(
                field_key=mapping.altitude_field,
                value_type=VALUE_TYPE_NUMBER,
                label="Altitude",
                unit="m",
                rendering=RENDERING_NUMBER,
            ),
            FieldDescriptor(
                field_key=mapping.battery_field,
                value_type=VALUE_TYPE_NUMBER,
                label="Battery",
                unit="%",
                rendering=RENDERING_NUMBER,
            ),
            FieldDescriptor(
                field_key=mapping.gateway_location_field,
                value_type=VALUE_TYPE_BOOLEAN,
                label="Position from gateway",
                unit=None,
                rendering=RENDERING_FLAG,
            ),
        ),
    )
