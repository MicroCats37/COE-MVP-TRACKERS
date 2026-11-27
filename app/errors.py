"""The failures of the service and the way they reach the wire.

A failure the service describes itself is a `CoeError`: it knows the status
it answers with and the code the consumer reads, so the transport never has
to guess them and the frontend never has to translate a status into a
meaning.
"""

from __future__ import annotations

from collections.abc import Mapping

__all__ = [
    "CoeError",
    "ConflictError",
    "InvalidRequestError",
    "ResourceNotFoundError",
    "UpstreamUnavailableError",
]


class CoeError(Exception):
    """The base of the failures the service describes itself.

    The `details` are optional: they are absent when the failure has nothing
    else to say, because an empty object would suggest a contract the
    consumer has to know about for nothing.
    """

    status_code: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, *, details: Mapping[str, object] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, object] | None = dict(details) if details else None


class ResourceNotFoundError(CoeError):
    """The resource the request asked for does not exist."""

    status_code = 404
    code = "NOT_FOUND"


class InvalidRequestError(CoeError):
    """The request carries a payload the service cannot accept."""

    status_code = 422
    code = "VALIDATION_ERROR"


class ConflictError(CoeError):
    """The request conflicts with the state that is already stored."""

    status_code = 409
    code = "CONFLICT"


class UpstreamUnavailableError(CoeError):
    """A storage the service reads from did not answer."""

    status_code = 502
    code = "UPSTREAM_UNAVAILABLE"
