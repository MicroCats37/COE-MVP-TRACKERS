"""The support of the tests of the realtime channel.

The tests of the channel never reach a deployment and they never need the
`TestClient` of the framework: the client runs the application in a loop of
its own and the database of the test lives in the loop of the test, so the
two could not meet. The probe speaks the protocol of ASGI by hand and runs
in the loop of the test, where everything else of the suite lives.
"""

from __future__ import annotations

import asyncio

from starlette.applications import Starlette
from starlette.types import Message, Scope

__all__ = ["WebSocketProbe"]

# The path of the channel of the alerts.
ALERTS_CHANNEL = "/api/v1/ws/alerts"


class WebSocketProbe:
    """A client of the channel of the service.

    The probe opens the connection, it records what the service sends and it
    closes the connection when the test is done with it.
    """

    def __init__(self, application: Starlette, path: str = ALERTS_CHANNEL) -> None:
        self._application = application
        self._path = path
        self._incoming: asyncio.Queue[Message] = asyncio.Queue()
        self._messages: asyncio.Queue[str] = asyncio.Queue()
        self._handshake = asyncio.Event()
        self._accepted = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def open(self) -> None:
        """Opens the connection and waits for the service to accept it."""
        self._task = asyncio.create_task(self._run())
        await asyncio.wait_for(self._accepted.wait(), timeout=5.0)

    async def _run(self) -> None:
        scope: Scope = {
            "type": "websocket",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "scheme": "ws",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
            "root_path": "",
            "path": self._path,
            "raw_path": self._path.encode(),
            "query_string": b"",
            "headers": [(b"host", b"testserver")],
            "app": self._application,
        }
        await self._application(scope, self._receive, self._send)

    async def _receive(self) -> Message:
        """The messages that the client sends."""
        if not self._handshake.is_set():
            self._handshake.set()
            return {"type": "websocket.connect"}
        return await self._incoming.get()

    async def _send(self, message: Message) -> None:
        """The messages that the service sends."""
        if message["type"] == "websocket.accept":
            self._accepted.set()
        elif message["type"] == "websocket.send":
            self._messages.put_nowait(str(message.get("text", "")))

    async def receive_text(self, timeout: float = 5.0) -> str:
        """The next message that the service sends."""
        return await asyncio.wait_for(self._messages.get(), timeout=timeout)

    async def close(self) -> None:
        """Closes the connection."""
        if self._task is None:
            return
        await self._incoming.put({"type": "websocket.disconnect", "code": 1000})
        try:
            await asyncio.wait_for(self._task, timeout=5.0)
        except TimeoutError:  # pragma: no cover - the channel did not let go
            self._task.cancel()
        self._task = None
