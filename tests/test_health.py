"""The HTTP surface of the service.

The suite proves the two things the consumer of the API reads first: a
successful answer carries the envelope of the wire, and a failure carries it
too.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.factory import create_app


@pytest.fixture
def client(valid_environment: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client of an application built with a known configuration."""
    application = create_app(load_settings(env_file=None))
    with TestClient(application) as test_client:
        yield test_client


def test_the_health_route_answers_with_the_envelope(client: TestClient) -> None:
    """The health route answers with the identity of the running service."""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "data": {
            "status": "ok",
            "service": "temporary-coe-api",
            "environment": "development",
            "version": "0.1.0",
        },
    }


def test_an_unknown_route_answers_with_the_failure_envelope(client: TestClient) -> None:
    """A failure answers with the same shape as a successful answer."""
    response = client.get("/a-route-that-does-not-exist")

    assert response.status_code == 404
    assert response.json() == {
        "success": False,
        "data": None,
        "error": {"code": "NOT_FOUND", "message": "Not Found"},
    }


def test_the_allowed_origin_is_answered(valid_environment: pytest.MonkeyPatch) -> None:
    """The browser of an allowed origin receives the headers of the CORS."""
    valid_environment.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
    application = create_app(load_settings(env_file=None))

    with TestClient(application) as client:
        response = client.options(
            "/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_the_unknown_origin_is_not_answered(valid_environment: pytest.MonkeyPatch) -> None:
    """The browser of an origin that is not allowed receives no grant."""
    valid_environment.setenv("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
    application = create_app(load_settings(env_file=None))

    with TestClient(application) as client:
        response = client.options(
            "/health",
            headers={
                "Origin": "http://localhost:4000",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert "access-control-allow-origin" not in response.headers


def test_the_service_answers_without_any_origin(valid_environment: pytest.MonkeyPatch) -> None:
    """A service without an allowlist answers the browser of nobody."""
    valid_environment.setenv("CORS_ALLOWED_ORIGINS", "")
    application = create_app(load_settings(env_file=None))

    with TestClient(application) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
