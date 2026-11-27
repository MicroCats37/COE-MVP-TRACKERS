"""The presenter of the descriptors of the telemetry.

The descriptors travel apart from the values: the answer of the route carries
the label, the unit and the rendering of every field of the schema, and the
history of a tracker carries the values alone.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.application.descriptors import FieldDescriptor, TelemetryDescriptors

__all__ = ["DescriptorResponse", "FieldDescriptorResponse", "present_descriptors"]


class FieldDescriptorResponse(BaseModel):
    """The descriptor of one field of the schema of the telemetry."""

    model_config = ConfigDict(populate_by_name=True)

    field_key: str = Field(alias="fieldKey")
    value_type: str = Field(alias="valueType")
    label: str
    unit: str | None = None
    rendering: str | None = None


class DescriptorResponse(BaseModel):
    """The catalog of the fields of the schema of the telemetry."""

    model_config = ConfigDict(populate_by_name=True)

    schema_ref: str = Field(alias="schemaRef")
    fields: list[FieldDescriptorResponse]


def present_field(field: FieldDescriptor) -> FieldDescriptorResponse:
    """The descriptor of one field, as the consumer reads it."""
    return FieldDescriptorResponse(
        field_key=field.field_key,
        value_type=field.value_type,
        label=field.label,
        unit=field.unit,
        rendering=field.rendering,
    )


def present_descriptors(descriptors: TelemetryDescriptors) -> DescriptorResponse:
    """The catalog of the fields of the schema, as the consumer reads it."""
    return DescriptorResponse(
        schema_ref=descriptors.schema_ref,
        fields=[present_field(field) for field in descriptors.fields],
    )
