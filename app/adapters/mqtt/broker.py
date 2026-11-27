"""The URL of the broker of MQTT, read and validated.

The broker of the deployment speaks MQTT over **WebSockets**: the URL of the
broker carries the scheme of the transport (`ws://` or `wss://`), the host, the
port and the path of the listener.

Two rules of the reading:

- the **path of the listener comes from the URL**. It is not written in the
  code: a deployment whose broker listens on `/mqtt` and a deployment whose
  broker listens on another path are configured the same way;
- a URL that carries **credentials** is refused: the credentials of the
  broker travel in the configuration of the service and never in the URL, so
  that a URL can be written in a log without leaking anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

__all__ = ["DEFAULT_WEBSOCKET_PATH", "BrokerEndpoint", "parse_broker_url"]

# The path of the listener when the URL of the broker carries none. It is the
# path that Mosquitto uses by default; a deployment whose broker listens on
# another path names it in the URL.
DEFAULT_WEBSOCKET_PATH = "/mqtt"

# The port of the transport when the URL of the broker carries none.
_DEFAULT_PORTS = {"ws": 80, "wss": 443}


@dataclass(frozen=True)
class BrokerEndpoint:
    """The broker of MQTT, as the transport needs it.

    The endpoint is the host, the port, the path of the listener and whether
    the transport is encrypted. The URL is kept for the logs and for the
    diagnostics, and it never carries a credential.
    """

    host: str
    port: int
    path: str
    secure: bool

    @property
    def url(self) -> str:
        """The URL of the broker, without any credential."""
        scheme = "wss" if self.secure else "ws"
        return f"{scheme}://{self.host}:{self.port}{self.path}"


def parse_broker_url(value: str, *, default_path: str = DEFAULT_WEBSOCKET_PATH) -> BrokerEndpoint:
    """Reads the URL of the broker over WebSockets.

    A URL that is not a WebSocket URL is refused here and not at the first
    connection: a configuration mistake that survives the startup is a
    mistake that the operator finds at 3 in the morning.
    """
    raw = value.strip()
    if not raw:
        raise ValueError("the URL of the broker of MQTT is empty")

    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS:
        raise ValueError("the URL of the broker of MQTT must start with ws:// or wss://")
    if not parts.hostname:
        raise ValueError("the URL of the broker of MQTT carries no host")
    if parts.username or parts.password:
        raise ValueError("the URL of the broker of MQTT must not carry credentials")

    try:
        port = parts.port
    except ValueError as error:
        raise ValueError("the port of the broker of MQTT is not a valid one") from error

    path = parts.path
    if path in ("", "/"):
        path = default_path
    if not path.startswith("/"):
        path = "/" + path

    return BrokerEndpoint(
        host=parts.hostname,
        port=port if port is not None else _DEFAULT_PORTS[scheme],
        path=path,
        secure=scheme == "wss",
    )
