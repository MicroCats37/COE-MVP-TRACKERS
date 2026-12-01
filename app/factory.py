"""The composition root of the service.

The factory is the only place that knows how the pieces fit together: the
middleware, the routers and the handlers of the failures. Everything else
receives what it needs through its own arguments.

The configuration is read and validated **here**: a configuration that is
missing stops the process before it accepts a request.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.adapters.database import Database
from app.adapters.influx import (
    InfluxQueryClient,
    InfluxTelemetryRepository,
    build_telemetry_repository,
    create_influx_client,
)
from app.adapters.mqtt import (
    AsyncMessageDispatcher,
    MqttConfirmationSubscriber,
    parse_broker_url,
)
from app.api.alerts import router as alerts_router
from app.api.descriptors import router as descriptors_router
from app.api.geofences import router as geofences_router
from app.api.health import router as health_router
from app.api.incidents import router as incidents_router
from app.api.realtime import AlertConnectionManager
from app.api.realtime import router as realtime_router
from app.api.trackers import router as trackers_router
from app.application.alerts import AlertService
from app.application.confirmations import ConfirmationService
from app.application.incidents import IncidentService
from app.config import Settings, get_settings
from app.errors import CoeError
from app.presentation.envelope import failure_envelope

__all__ = ["create_app"]

_LOGGER = logging.getLogger(__name__)

# The code that answers a status the service did not describe itself.
_CODES_BY_STATUS = {
    400: "VALIDATION_ERROR",
    401: "UNAUTHORIZED",
    403: "UNAUTHORIZED",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
}

# The routers of the domain of the COE. They mount under the prefix of the
# configuration and the health route stays outside of it: it is a probe of
# the process and not a resource of the domain.
_DOMAIN_ROUTERS = (
    trackers_router,
    descriptors_router,
    alerts_router,
    incidents_router,
    geofences_router,
    realtime_router,
)


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Opens the storages with the process and closes them with it.

    The client of InfluxDB is built **inside** the running loop of the
    process, because the asynchronous client of InfluxDB opens its
    connection right away. The gateway of the telemetry is built with it and
    kept in the state of the application, so every route reads the same one.

    The database of the context is opened with the process too, and its
    schema is created when it does not exist yet: the database is disposable
    and it is created from the models instead of being migrated.

    The service of the alerts is built with the process as well, with the
    database of the context, with the gateway of the telemetry and with the
    manager of the connections of the realtime channel.

    The subscriber of the **confirmations** of MQTT is started with the
    process and stopped with it: the network loop of the client runs in a
    thread of its own and the process joins it before it leaves. The
    subscriber that the caller injected is started and stopped by the process
    as well — the object belongs to the caller and its life belongs to the
    process.

    A gateway or a database that the caller injected is **not** closed here:
    the caller that built it is the one that owns it.
    """
    settings: Settings = application.state.settings
    client = None
    if application.state.telemetry is None:
        client = create_influx_client(settings)
        application.state.influx_client = client
        application.state.telemetry = build_telemetry_repository(
            settings,
            InfluxQueryClient(client, token=settings.influx_token.get_secret_value()),
        )

    owns_database = application.state.database is None
    if owns_database:
        application.state.database = Database(settings.database_url.get_secret_value())
    database: Database = application.state.database
    await database.create_schema()

    application.state.incident_service = IncidentService(
        database,
        application.state.realtime,
        window_seconds=settings.incident_window_seconds,
        confirmation_threshold=settings.incident_confirmation_threshold,
    )
    application.state.alert_service = AlertService(
        database,
        application.state.telemetry,
        application.state.realtime,
        incidents=application.state.incident_service,
    )
    application.state.confirmation_service = ConfirmationService(
        database,
        application.state.telemetry,
        application.state.alert_service,
        application.state.realtime,
        topic=settings.mqtt_confirmation_topic,
        event_window_seconds=settings.mqtt_confirmation_event_window_seconds,
        # The service of the incidents is the one that closes them: a report
        # that arrives **without** the alarm says that the emergency of the
        # tracker is over, and nobody else knows that.
        incidents=application.state.incident_service,
    )

    subscriber = application.state.mqtt
    if subscriber is None:
        subscriber = _build_subscriber(settings, application)
        application.state.mqtt = subscriber

    try:
        if subscriber is not None:
            subscriber.start()
        yield
    finally:
        if subscriber is not None:
            subscriber.stop()
        if owns_database:
            await database.dispose()
        if client is not None:
            await client.close()


def _build_subscriber(
    settings: Settings,
    application: FastAPI,
) -> MqttConfirmationSubscriber | None:
    """The subscriber of the confirmations, or nothing when there is no broker.

    A deployment without a broker of MQTT does not receive the confirmations
    of the persistence and it says so when it starts: a service that is
    silent about it looks like a service that works.
    """
    if not settings.trigger_mqtt:
        _LOGGER.warning("the confirmations of MQTT are disabled: no broker is configured")
        return None

    endpoint = parse_broker_url(settings.trigger_mqtt, default_path=settings.mqtt_websocket_path)
    password = (
        None
        if settings.trigger_mqtt_password is None
        else settings.trigger_mqtt_password.get_secret_value()
    )
    dispatcher = AsyncMessageDispatcher(
        asyncio.get_running_loop(),
        application.state.confirmation_service.handle,
    )
    return MqttConfirmationSubscriber(
        endpoint,
        topic=settings.mqtt_confirmation_topic,
        on_message=dispatcher,
        qos=settings.mqtt_confirmation_qos,
        client_id=settings.mqtt_client_id,
        username=settings.trigger_mqtt_username,
        password=password,
        keepalive_seconds=settings.mqtt_keepalive_seconds,
        reconnect_min_seconds=settings.mqtt_reconnect_min_seconds,
        reconnect_max_seconds=settings.mqtt_reconnect_max_seconds,
    )


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    telemetry: InfluxTelemetryRepository | None = None,
    realtime: AlertConnectionManager | None = None,
    mqtt: MqttConfirmationSubscriber | None = None,
) -> FastAPI:
    """Builds the application of the service.

    The settings are read when they are not given, and a configuration that
    is invalid raises `SettingsError` before the application exists.

    The database, the gateway of the telemetry and the manager of the
    realtime channel are built by the process when they are not given. A
    caller that injects them owns them: the process opens nothing and
    closes nothing. The subscriber of MQTT is the exception: the process
    starts it and stops it, whoever built it.
    """
    resolved = settings if settings is not None else get_settings()

    application = FastAPI(
        title="Temporary COE API",
        version=__version__,
        summary="The HTTP API of the COE tracker console.",
        lifespan=_lifespan,
        description=(
            "A standalone service that reads the telemetry of InfluxDB and the "
            "context of the COE from its database while the generic Nest "
            "platform is still in progress."
        ),
    )
    application.state.settings = resolved
    application.state.database = database
    application.state.telemetry = telemetry
    application.state.realtime = realtime if realtime is not None else AlertConnectionManager()
    application.state.mqtt = mqtt

    application.add_middleware(
        CORSMiddleware,
        # An empty list serves no cross origin answer at all, which is the
        # safe state of a machine that serves nobody but itself.
        allow_origins=list(resolved.cors_allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Accept", "Content-Type"],
    )

    application.include_router(health_router)
    for domain_router in _DOMAIN_ROUTERS:
        application.include_router(domain_router, prefix=resolved.api_prefix)

    _register_error_handlers(application)

    return application


def _register_error_handlers(application: FastAPI) -> None:
    """Makes every failure answer with the envelope of the wire.

    A failure that escapes these handlers answers with the default body of
    the framework, and a consumer that reads `success` would find nothing
    there.
    """

    @application.exception_handler(CoeError)
    async def handle_coe_error(request: Request, error: CoeError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=failure_envelope(error.code, error.message, error.details),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=failure_envelope(
                "VALIDATION_ERROR",
                "The request does not carry a valid payload.",
                _field_errors(error),
            ),
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request,
        error: StarletteHTTPException,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=failure_envelope(
                _CODES_BY_STATUS.get(error.status_code, "HTTP_ERROR"),
                _message_of(error),
            ),
            headers=getattr(error, "headers", None),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        # The exception is not described to the consumer: it may carry a
        # secret of the deployment. The log of the process keeps it.
        return JSONResponse(
            status_code=500,
            content=failure_envelope(
                "INTERNAL_ERROR",
                "The service failed to answer the request.",
            ),
        )


def _field_errors(error: RequestValidationError) -> dict[str, list[str]]:
    """Groups the errors of a request by the field that broke.

    The frontend reads the map as the errors of the real fields, so the
    location of the error has to be the path of the field and not the path
    of the body.
    """
    fields: dict[str, list[str]] = {}
    for item in error.errors():
        location = ".".join(str(part) for part in item["loc"]) or "body"
        fields.setdefault(location, []).append(item["msg"])
    return fields


def _message_of(error: StarletteHTTPException) -> str:
    """Reads the message of a failure the framework described."""
    if isinstance(error.detail, str) and error.detail:
        return error.detail
    return "The request could not be answered."
