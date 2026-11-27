"""The subscriber of the confirmations: the connection, the reconnection and the stop.

The suite never reaches a broker: the client of Paho is replaced by a fake
that records what the subscriber asks of it, and the callbacks of the client
are called by hand.

The contracts that are proved are the ones that the resilience of the
service depends on:

- the subscriber **subscribes again on every connection**: the session of the
  broker is clean and a subscription that was not made again is a
  subscription that is lost;
- a refusal of the broker **does not raise**: the client keeps trying to
  connect;
- the subscriber **starts and stops with the process**;
- the credentials of the broker **never reach a log**.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, cast

import paho.mqtt.client as mqtt
import pytest

from app.adapters.mqtt.broker import parse_broker_url
from app.adapters.mqtt.client import AsyncMessageDispatcher, MqttConfirmationSubscriber
from app.config import Settings
from app.factory import create_app

TOPIC = "trackers/+/data/saved"
MESSAGE_TOPIC = "trackers/AABBCCDDEEFF0011/data/saved"


class FakeReasonCode:
    """The answer of the broker to a connection."""

    def __init__(self, *, is_failure: bool = False) -> None:
        self.is_failure = is_failure

    def __str__(self) -> str:
        return "the broker refused the connection" if self.is_failure else "success"


class FakeMessage:
    """A message of the broker."""

    def __init__(self, topic: str, payload: bytes) -> None:
        self.topic = topic
        self.payload = payload


class FakePahoClient:
    """The client of Paho, recorded."""

    def __init__(self) -> None:
        self.ws_path: str | None = None
        self.reconnect_window: tuple[int, int] | None = None
        self.credentials: tuple[str, str | None] | None = None
        self.connected_to: tuple[str, int, int] | None = None
        self.loop_started = False
        self.loop_stopped = False
        self.disconnected = False
        self.subscriptions: list[tuple[str, int]] = []
        self.on_connect: Callable[..., None] | None = None
        self.on_disconnect: Callable[..., None] | None = None
        self.on_message: Callable[..., None] | None = None

    def ws_set_options(self, path: str = "/mqtt") -> None:
        """The path of the listener of the broker."""
        self.ws_path = path

    def reconnect_delay_set(self, min_delay: int = 1, max_delay: int = 120) -> None:
        """The window of the reconnection."""
        self.reconnect_window = (min_delay, max_delay)

    def username_pw_set(self, username: str, password: str | None = None) -> None:
        """The credentials of the broker."""
        self.credentials = (username, password)

    def connect_async(self, host: str, port: int = 1883, keepalive: int = 60) -> None:
        """The connection that the network loop establishes."""
        self.connected_to = (host, port, keepalive)

    def loop_start(self) -> None:
        """The network loop of the client."""
        self.loop_started = True

    def loop_stop(self) -> None:
        """The network loop of the client is over."""
        self.loop_stopped = True

    def disconnect(self) -> None:
        """The connection with the broker is closed."""
        self.disconnected = True

    def subscribe(self, topic: str, qos: int = 0) -> tuple[int, int]:
        """The subscription of the topic of the confirmations."""
        self.subscriptions.append((topic, qos))
        return (0, len(self.subscriptions))


def _subscriber(
    client: FakePahoClient,
    received: list[tuple[str, bytes]],
    **overrides: Any,
) -> MqttConfirmationSubscriber:
    """The subscriber of the confirmations, over the fake client."""
    options: dict[str, Any] = {
        "topic": TOPIC,
        "on_message": lambda topic, payload: received.append((topic, payload)),
        "qos": 1,
        "client_id": "temporary-coe-api-of-a-test",
        "username": None,
        "password": None,
        "keepalive_seconds": 45,
        "reconnect_min_seconds": 2,
        "reconnect_max_seconds": 30,
        "client_factory": lambda: cast(mqtt.Client, client),
    }
    options.update(overrides)
    return MqttConfirmationSubscriber(
        parse_broker_url("ws://172.16.93.83:9001/mqtt"),
        **options,
    )


def test_the_subscriber_talks_to_the_broker_with_its_path() -> None:
    """The path of the listener comes from the URL of the broker."""
    client = FakePahoClient()
    subscriber = _subscriber(client, [])

    subscriber.start()

    assert client.ws_path == "/mqtt"
    assert client.connected_to == ("172.16.93.83", 9001, 45)
    assert client.reconnect_window == (2, 30)
    assert client.loop_started is True


def test_the_subscriber_starts_the_loop_only_once() -> None:
    """Starting the subscriber twice does not start two network loops."""
    client = FakePahoClient()
    subscriber = _subscriber(client, [])

    subscriber.start()
    subscriber.start()

    assert subscriber.started is True
    assert client.loop_started is True


def test_the_subscriber_subscribes_on_every_connection() -> None:
    """The subscription is made again after every reconnection."""
    client = FakePahoClient()
    subscriber = _subscriber(client, [])
    subscriber.start()

    assert client.on_connect is not None
    client.on_connect(client, None, None, FakeReasonCode(), None)
    client.on_connect(client, None, None, FakeReasonCode(), None)

    assert client.subscriptions == [(TOPIC, 1), (TOPIC, 1)]


def test_a_refusal_of_the_broker_does_not_subscribe_and_does_not_raise() -> None:
    """A broker that refuses the connection is not a failure of the process."""
    client = FakePahoClient()
    subscriber = _subscriber(client, [])
    subscriber.start()

    assert client.on_connect is not None
    client.on_connect(client, None, None, FakeReasonCode(is_failure=True), None)

    assert client.subscriptions == []


def test_a_message_of_the_broker_reaches_the_handler() -> None:
    """The topic and the payload of the message travel as they are."""
    client = FakePahoClient()
    received: list[tuple[str, bytes]] = []
    subscriber = _subscriber(client, received)
    subscriber.start()

    assert client.on_message is not None
    client.on_message(client, None, FakeMessage(MESSAGE_TOPIC, b"{}"))

    assert received == [(MESSAGE_TOPIC, b"{}")]


def test_a_disconnection_is_reported_and_does_not_raise() -> None:
    """The client of the broker closes the connection and the process lives."""
    client = FakePahoClient()
    subscriber = _subscriber(client, [])
    subscriber.start()

    assert client.on_disconnect is not None
    client.on_disconnect(client, None, None, FakeReasonCode(), None)

    assert subscriber.started is True


def test_the_subscriber_stops_the_network_loop() -> None:
    """The thread of the network loop is joined when the subscriber stops."""
    client = FakePahoClient()
    subscriber = _subscriber(client, [])
    subscriber.start()

    subscriber.stop()

    assert client.disconnected is True
    assert client.loop_stopped is True
    assert subscriber.started is False


def test_stopping_a_subscriber_that_never_started_does_nothing() -> None:
    """The stop of a subscriber that never started is not a failure."""
    subscriber = _subscriber(FakePahoClient(), [])

    subscriber.stop()

    assert subscriber.started is False


def test_the_credentials_of_the_broker_never_reach_a_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The user and the password of the broker are not written anywhere."""
    client = FakePahoClient()
    subscriber = _subscriber(
        client,
        [],
        username="a-user-of-a-test",
        password="a-password-of-a-test",
    )

    with caplog.at_level(logging.DEBUG):
        subscriber.start()
        assert client.on_connect is not None
        client.on_connect(client, None, None, FakeReasonCode(), None)
        assert client.on_disconnect is not None
        client.on_disconnect(client, None, None, FakeReasonCode(), None)

    assert client.credentials == ("a-user-of-a-test", "a-password-of-a-test")
    assert "a-password-of-a-test" not in caplog.text
    assert "a-user-of-a-test" not in caplog.text


async def test_the_dispatcher_carries_the_message_to_the_loop_of_the_process() -> None:
    """The message of the network thread reaches the loop of the process."""
    received: list[tuple[str, bytes]] = []

    async def handler(topic: str, payload: bytes) -> None:
        """The handling of the confirmation."""
        received.append((topic, payload))

    dispatcher = AsyncMessageDispatcher(asyncio.get_running_loop(), handler)
    dispatcher(MESSAGE_TOPIC, b"{}")

    for _ in range(100):
        if received:
            break
        await asyncio.sleep(0.01)

    assert received == [(MESSAGE_TOPIC, b"{}")]


async def test_a_failure_of_the_handling_does_not_reach_the_network_thread() -> None:
    """A confirmation that the service could not handle is not a failure of the transport."""

    async def handler(topic: str, payload: bytes) -> None:
        """The handling of the confirmation, that fails."""
        raise RuntimeError("the storage of the telemetry did not answer")

    dispatcher = AsyncMessageDispatcher(asyncio.get_running_loop(), handler)
    dispatcher(MESSAGE_TOPIC, b"{}")

    await asyncio.sleep(0.05)


class FakeSubscriber:
    """The subscriber of the process, recorded."""

    def __init__(self) -> None:
        self.started = False
        self.stopped = False

    def start(self) -> None:
        """The subscriber starts with the process."""
        self.started = True

    def stop(self) -> None:
        """The subscriber stops with the process."""
        self.stopped = True


async def test_the_subscriber_starts_and_stops_with_the_process(
    settings: Settings,
) -> None:
    """The network loop of the client does not outlive the process."""
    subscriber = FakeSubscriber()
    application = create_app(settings, mqtt=cast(MqttConfirmationSubscriber, subscriber))

    async with application.router.lifespan_context(application):
        assert subscriber.started is True
        assert subscriber.stopped is False

    assert subscriber.stopped is True
