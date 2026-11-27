"""The mapping between the telemetry of InfluxDB and the adapter.

The names of the measurements, of the tags and of the fields of InfluxDB
belong to the **deployment** that writes the telemetry, not to the service.
The adapter therefore does not assume them: it reads them from this mapping.

The defaults are the names that were observed in the deployment of the COE —
the measurements `Geolocalizadores_LoRa` and `Geolocalizadores_Eventos`, the
tag `devEui` and the fields `latitude`, `longitude`, `altitude`, `battery`,
`event_id`, `event_name` and `event_type`. Every one of them is overridable
through the configuration, so a deployment that writes the telemetry with
another name does not need a change of the code.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings

__all__ = [
    "DEFAULT_ALTITUDE_FIELD",
    "DEFAULT_BATTERY_FIELD",
    "DEFAULT_DEV_EUI_TAG",
    "DEFAULT_DEVICE_NAME_TAG",
    "DEFAULT_EVENTS_MEASUREMENT",
    "DEFAULT_EVENT_ID_FIELD",
    "DEFAULT_EVENT_NAME_FIELD",
    "DEFAULT_EVENT_TYPE_FIELD",
    "DEFAULT_EVENT_TYPE_TAG",
    "DEFAULT_GATEWAY_LOCATION_FIELD",
    "DEFAULT_LATITUDE_FIELD",
    "DEFAULT_LONGITUDE_FIELD",
    "DEFAULT_TELEMETRY_MEASUREMENT",
    "InfluxSchemaMapping",
]

DEFAULT_TELEMETRY_MEASUREMENT = "Geolocalizadores_LoRa"
DEFAULT_EVENTS_MEASUREMENT = "Geolocalizadores_Eventos"
DEFAULT_DEV_EUI_TAG = "devEui"
DEFAULT_DEVICE_NAME_TAG = "deviceName"
DEFAULT_EVENT_TYPE_TAG = "eventType"
DEFAULT_LATITUDE_FIELD = "latitude"
DEFAULT_LONGITUDE_FIELD = "longitude"
DEFAULT_ALTITUDE_FIELD = "altitude"
DEFAULT_BATTERY_FIELD = "battery"
DEFAULT_GATEWAY_LOCATION_FIELD = "is_gateway_location"
DEFAULT_EVENT_ID_FIELD = "event_id"
DEFAULT_EVENT_NAME_FIELD = "event_name"
DEFAULT_EVENT_TYPE_FIELD = "event_type"


@dataclass(frozen=True)
class InfluxSchemaMapping:
    """The names of the schema of the deployment of the telemetry."""

    telemetry_measurement: str = DEFAULT_TELEMETRY_MEASUREMENT
    events_measurement: str = DEFAULT_EVENTS_MEASUREMENT
    dev_eui_tag: str = DEFAULT_DEV_EUI_TAG
    device_name_tag: str = DEFAULT_DEVICE_NAME_TAG
    event_type_tag: str = DEFAULT_EVENT_TYPE_TAG
    latitude_field: str = DEFAULT_LATITUDE_FIELD
    longitude_field: str = DEFAULT_LONGITUDE_FIELD
    altitude_field: str = DEFAULT_ALTITUDE_FIELD
    battery_field: str = DEFAULT_BATTERY_FIELD
    gateway_location_field: str = DEFAULT_GATEWAY_LOCATION_FIELD
    event_id_field: str = DEFAULT_EVENT_ID_FIELD
    event_name_field: str = DEFAULT_EVENT_NAME_FIELD
    event_type_field: str = DEFAULT_EVENT_TYPE_FIELD

    @classmethod
    def from_settings(cls, settings: Settings) -> InfluxSchemaMapping:
        """Reads the mapping from the configuration of the deployment.

        A value that the configuration does not name keeps the documented
        default: an operator overrides the name that changed and nothing
        else.
        """
        return cls(
            telemetry_measurement=(
                settings.influx_schema_telemetry_measurement or DEFAULT_TELEMETRY_MEASUREMENT
            ),
            events_measurement=(
                settings.influx_schema_events_measurement or DEFAULT_EVENTS_MEASUREMENT
            ),
            dev_eui_tag=settings.influx_schema_dev_eui_tag or DEFAULT_DEV_EUI_TAG,
            device_name_tag=settings.influx_schema_device_name_tag or DEFAULT_DEVICE_NAME_TAG,
            event_type_tag=settings.influx_schema_event_type_tag or DEFAULT_EVENT_TYPE_TAG,
            latitude_field=settings.influx_schema_latitude_field or DEFAULT_LATITUDE_FIELD,
            longitude_field=settings.influx_schema_longitude_field or DEFAULT_LONGITUDE_FIELD,
            altitude_field=settings.influx_schema_altitude_field or DEFAULT_ALTITUDE_FIELD,
            battery_field=settings.influx_schema_battery_field or DEFAULT_BATTERY_FIELD,
            gateway_location_field=(
                settings.influx_schema_gateway_location_field or DEFAULT_GATEWAY_LOCATION_FIELD
            ),
            event_id_field=settings.influx_schema_event_id_field or DEFAULT_EVENT_ID_FIELD,
            event_name_field=settings.influx_schema_event_name_field or DEFAULT_EVENT_NAME_FIELD,
            event_type_field=settings.influx_schema_event_type_field or DEFAULT_EVENT_TYPE_FIELD,
        )
