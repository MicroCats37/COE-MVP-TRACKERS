"""The adapter of MQTT: the confirmations of the persistence of Node-RED.

The package owns the transport of the confirmations: the URL of the broker,
the reading of the payload and of the topic, and the subscriber that listens
to them. Nothing else of the service knows how the broker is reached.
"""

from __future__ import annotations

from app.adapters.mqtt.broker import (
    DEFAULT_WEBSOCKET_PATH,
    BrokerEndpoint,
    parse_broker_url,
)
from app.adapters.mqtt.client import (
    AsyncMessageDispatcher,
    MessageHandler,
    MqttConfirmationSubscriber,
)
from app.adapters.mqtt.confirmations import (
    CONFIRMATION_EVENT,
    CONFIRMATION_STATUS_SUCCESS,
    Confirmation,
    InvalidConfirmation,
    dev_eui_of_topic,
    parse_confirmation,
)

__all__ = [
    "CONFIRMATION_EVENT",
    "CONFIRMATION_STATUS_SUCCESS",
    "DEFAULT_WEBSOCKET_PATH",
    "AsyncMessageDispatcher",
    "BrokerEndpoint",
    "Confirmation",
    "InvalidConfirmation",
    "MessageHandler",
    "MqttConfirmationSubscriber",
    "dev_eui_of_topic",
    "parse_broker_url",
    "parse_confirmation",
]
