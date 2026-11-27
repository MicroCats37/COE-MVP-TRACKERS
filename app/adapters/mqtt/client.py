"""The subscriber of the confirmations of MQTT, over WebSockets.

The subscriber is the **only** piece of the service that talks to the broker,
and it talks to it with the client of Eclipse Paho over the transport of
WebSockets.

Three rules of the subscriber:

- it **resists**: the connection is established in the background and the
  client reconnects with an exponential delay, and the subscription is made
  again on **every** connection — the session of the broker is clean, so a
  subscription that was not made again is a subscription that is lost;
- it **says nothing about the credentials**: the user and the password are
  given to the client and they never reach a log;
- it **starts and stops with the process**: the network loop of the client
  runs in a thread of its own and it is joined when the process stops.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from typing import Any

import paho.mqtt.client as mqtt

from app.adapters.mqtt.broker import BrokerEndpoint

__all__ = ["AsyncMessageDispatcher", "MqttConfirmationSubscriber"]

_LOGGER = logging.getLogger(__name__)

# The handler of a message of the transport: the topic and the payload.
MessageHandler = Callable[[str, bytes], None]

# The handler of a message of the transport, as the application writes it.
AsyncMessageHandler = Callable[[str, bytes], Awaitable[None]]


class AsyncMessageDispatcher:
    """Carries a message of the network thread to the loop of the process.

    The client of Paho delivers the messages in the thread of its network
    loop, and the application of the service is asynchronous: the message is
    handed to the loop of the process and the network thread goes on.

    A failure of the handling is reported in the log of the process and it
    never reaches the network thread: a message that the service could not
    handle is not the failure of the transport.
    """

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        handler: AsyncMessageHandler,
        logger: logging.Logger | None = None,
    ) -> None:
        self._loop = loop
        self._handler = handler
        self._logger = logger or _LOGGER

    def __call__(self, topic: str, payload: bytes) -> None:
        """Hands the message to the loop of the process."""
        try:
            future = asyncio.run_coroutine_threadsafe(self._handler(topic, payload), self._loop)
        except RuntimeError:
            self._logger.warning(
                "the loop of the process is closed; the message of %s was dropped", topic
            )
            return
        future.add_done_callback(self._report)

    def _report(self, future: Future[None]) -> None:
        """Reports a failure of the handling of a message."""
        if future.cancelled():
            return
        error = future.exception()
        if error is not None:
            self._logger.error("the confirmation of the persistence failed: %s", error)


class MqttConfirmationSubscriber:
    """The subscriber of the topic of the confirmations of the persistence."""

    def __init__(
        self,
        endpoint: BrokerEndpoint,
        *,
        topic: str,
        on_message: MessageHandler,
        qos: int = 1,
        client_id: str = "temporary-coe-api",
        username: str | None = None,
        password: str | None = None,
        keepalive_seconds: int = 60,
        reconnect_min_seconds: int = 1,
        reconnect_max_seconds: int = 60,
        client_factory: Callable[[], mqtt.Client] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._topic = topic
        self._on_message = on_message
        self._qos = qos
        self._client_id = client_id
        self._username = username
        self._password = password
        self._keepalive_seconds = keepalive_seconds
        self._reconnect_min_seconds = reconnect_min_seconds
        self._reconnect_max_seconds = reconnect_max_seconds
        self._client_factory = client_factory
        self._logger = logger or _LOGGER
        self._client: mqtt.Client | None = None

    @property
    def endpoint(self) -> BrokerEndpoint:
        """The broker the subscriber talks to."""
        return self._endpoint

    @property
    def topic(self) -> str:
        """The topic of the confirmations."""
        return self._topic

    @property
    def started(self) -> bool:
        """Whether the network loop of the client is running."""
        return self._client is not None

    def start(self) -> None:
        """Starts the subscriber.

        The connection is established **in the background**: the process does
        not wait for the broker to answer, and a broker that is down when the
        process starts is a broker that the client keeps looking for.
        """
        if self._client is not None:
            return

        client = (
            self._client_factory() if self._client_factory is not None else self._build_client()
        )
        client.ws_set_options(path=self._endpoint.path)
        client.reconnect_delay_set(
            min_delay=self._reconnect_min_seconds,
            max_delay=self._reconnect_max_seconds,
        )
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message_received
        if self._username:
            client.username_pw_set(self._username, self._password)

        client.connect_async(self._endpoint.host, self._endpoint.port, self._keepalive_seconds)
        client.loop_start()
        self._client = client
        self._logger.info(
            "the subscriber of the confirmations listens to %s on %s",
            self._topic,
            self._endpoint.url,
        )

    def stop(self) -> None:
        """Stops the subscriber and joins the thread of the network loop."""
        client = self._client
        if client is None:
            return
        self._client = None
        try:
            client.disconnect()
        finally:
            client.loop_stop()

    def _build_client(self) -> mqtt.Client:
        """The client of Paho of the subscriber."""
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self._client_id,
            transport="websockets",
        )

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        """Subscribes again on every connection of the broker.

        The session of the broker is clean, so a subscription that was not
        made again after a reconnection is a subscription that is gone. A
        refusal of the broker is reported and it is not raised: the client
        keeps trying to connect.
        """
        if getattr(reason_code, "is_failure", False):
            self._logger.warning("the broker refused the connection: %s", reason_code)
            return
        client.subscribe(self._topic, qos=self._qos)
        self._logger.info("the subscriber of the confirmations is subscribed to %s", self._topic)

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        """Reports that the connection with the broker was closed."""
        self._logger.info("the connection with the broker was closed: %s", reason_code)

    def _on_message_received(self, client: mqtt.Client, userdata: Any, message: Any) -> None:
        """Hands the message of the broker to the handler of the service."""
        self._on_message(message.topic, bytes(message.payload))
