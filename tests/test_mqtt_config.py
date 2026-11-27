"""The configuration of the confirmations of MQTT.

The URL of the broker is a URL of **WebSockets** and it carries the path of
the listener of the broker. A URL that is not a WebSocket URL is refused when
the configuration is read and not at the first connection.

The suite never reaches a broker: it reads the configuration and it reads the
URL.
"""

from __future__ import annotations

import pytest

from app.adapters.mqtt.broker import DEFAULT_WEBSOCKET_PATH, parse_broker_url
from app.config import SettingsError, load_settings


def test_the_url_of_the_broker_is_read_with_its_host_and_its_port() -> None:
    """The host and the port of the broker come from the URL."""
    endpoint = parse_broker_url("ws://172.16.93.83:9001/mqtt")

    assert endpoint.host == "172.16.93.83"
    assert endpoint.port == 9001
    assert endpoint.secure is False


def test_the_path_of_the_listener_comes_from_the_url() -> None:
    """The path of the listener is not written in the code."""
    endpoint = parse_broker_url("ws://172.16.93.83:9001/otro")

    assert endpoint.path == "/otro"


def test_the_url_without_a_path_falls_back_to_the_default_path() -> None:
    """A URL that carries no path uses the path that Mosquitto uses."""
    endpoint = parse_broker_url("ws://172.16.93.83:9001")

    assert endpoint.path == DEFAULT_WEBSOCKET_PATH


def test_the_secure_transport_uses_the_port_of_https() -> None:
    """A `wss://` URL without a port is the port of HTTPS."""
    endpoint = parse_broker_url("wss://broker/mqtt")

    assert endpoint.port == 443
    assert endpoint.secure is True
    assert endpoint.url == "wss://broker:443/mqtt"


def test_a_url_that_is_not_a_websocket_url_is_refused() -> None:
    """A URL of `http://` is not a transport of MQTT."""
    with pytest.raises(ValueError):
        parse_broker_url("http://172.16.93.83:9001")


def test_a_url_that_carries_credentials_is_refused() -> None:
    """The credentials of the broker never travel in the URL."""
    with pytest.raises(ValueError):
        parse_broker_url("ws://a-user:a-password@broker:9001/mqtt")


def test_a_url_without_a_host_is_refused() -> None:
    """A URL without a host names no broker."""
    with pytest.raises(ValueError):
        parse_broker_url("ws://")


def test_an_empty_url_is_refused() -> None:
    """An empty URL is not the URL of a broker."""
    with pytest.raises(ValueError):
        parse_broker_url("   ")


def test_the_configuration_refuses_a_url_that_is_not_a_websocket_url(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The mistake of the operator stops the process with a clear message."""
    valid_environment.setenv("TRIGGER_MQTT", "http://172.16.93.83:9001")

    with pytest.raises(SettingsError) as failure:
        load_settings(env_file=None)

    assert "TRIGGER_MQTT" in str(failure.value)


def test_the_configuration_accepts_the_url_of_the_deployment(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The URL of the broker of the deployment reaches the configuration."""
    valid_environment.setenv("TRIGGER_MQTT", "ws://172.16.93.83:9001")

    configuration = load_settings(env_file=None)

    assert configuration.trigger_mqtt == "ws://172.16.93.83:9001"


def test_the_broker_is_optional(valid_environment: pytest.MonkeyPatch) -> None:
    """A deployment without a broker starts and does not receive confirmations."""
    configuration = load_settings(env_file=None)

    assert configuration.trigger_mqtt is None
    assert configuration.trigger_mqtt_username is None
    assert configuration.trigger_mqtt_password is None


def test_the_topic_of_the_confirmations_carries_one_wildcard(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The topic of the deployment is the default one."""
    configuration = load_settings(env_file=None)

    assert configuration.mqtt_confirmation_topic == "trackers/+/data/saved"
    assert configuration.mqtt_confirmation_qos == 1


def test_the_topic_of_the_confirmations_is_configurable(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """A deployment that publishes on another topic names it."""
    valid_environment.setenv("MQTT_CONFIRMATION_TOPIC", "coe/+/persisted")

    configuration = load_settings(env_file=None)

    assert configuration.mqtt_confirmation_topic == "coe/+/persisted"


def test_a_topic_without_a_wildcard_is_refused(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The identity of a tracker is read from the wildcard of the topic."""
    valid_environment.setenv("MQTT_CONFIRMATION_TOPIC", "trackers/data/saved")

    with pytest.raises(SettingsError) as failure:
        load_settings(env_file=None)

    assert "MQTT_CONFIRMATION_TOPIC" in str(failure.value)


def test_a_topic_with_two_wildcards_is_refused(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The identity of a confirmation is read from one level and not from two."""
    valid_environment.setenv("MQTT_CONFIRMATION_TOPIC", "trackers/+/+/saved")

    with pytest.raises(SettingsError):
        load_settings(env_file=None)


def test_a_wildcard_that_is_not_a_whole_level_is_refused(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """MQTT only accepts a wildcard that occupies a whole level."""
    valid_environment.setenv("MQTT_CONFIRMATION_TOPIC", "trackers/data+/saved")

    with pytest.raises(SettingsError):
        load_settings(env_file=None)


def test_the_credentials_of_the_broker_are_optional_and_secret(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The password of the broker is a secret and it never shows itself."""
    valid_environment.setenv("TRIGGER_MQTT_USERNAME", "a-user-of-a-test")
    valid_environment.setenv("TRIGGER_MQTT_PASSWORD", "a-password-of-a-test")

    configuration = load_settings(env_file=None)

    assert configuration.trigger_mqtt_username == "a-user-of-a-test"
    assert configuration.trigger_mqtt_password is not None
    assert configuration.trigger_mqtt_password.get_secret_value() == "a-password-of-a-test"
    assert "a-password-of-a-test" not in repr(configuration)


def test_the_window_of_the_events_of_a_confirmation_is_bounded(
    valid_environment: pytest.MonkeyPatch,
) -> None:
    """The window that surrounds a persistence cannot be empty."""
    valid_environment.setenv("MQTT_CONFIRMATION_EVENT_WINDOW_SECONDS", "0")

    with pytest.raises(SettingsError):
        load_settings(env_file=None)
