"""The entry point of the process.

`uvicorn app.main:app` imports this module and reads the attribute `app`:
the application is built at that exact moment, so the configuration is
validated before the server accepts its first request. A configuration that
is invalid stops the import with a message that names the value that is
missing.
"""

from __future__ import annotations

import uvicorn

from app.config import get_settings
from app.factory import create_app

__all__ = ["app", "run"]

app = create_app()


def run() -> None:
    """Runs the service with the configuration of the environment."""
    settings = get_settings()
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
