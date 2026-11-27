"""The transport envelope of the API.

The frontend owns the shape of the wire and this module is its Python twin:

```jsonc
// a successful answer
{ "success": true, "data": { "id": "..." } }

// a failure
{ "success": false, "data": null,
  "error": { "code": "NOT_FOUND", "message": "..." } }
```

The envelope never hides a field: `data` is always present, even when it is
`null`, because a consumer that reads `data` has to find it there.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel

__all__ = ["ErrorDetail", "SuccessEnvelope", "failure_envelope", "success_envelope"]


class SuccessEnvelope[DataT](BaseModel):
    """The envelope of a successful answer."""

    success: Literal[True] = True
    data: DataT


class ErrorDetail(BaseModel):
    """The description of a failure, as the consumer reads it."""

    code: str
    message: str
    details: dict[str, object] | None = None


def success_envelope[DataT](data: DataT) -> SuccessEnvelope[DataT]:
    """Wraps a payload in the envelope of a successful answer."""
    return SuccessEnvelope(data=data)


def failure_envelope(
    code: str,
    message: str,
    details: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Builds the body of a failure.

    The `details` are absent when there is nothing to say about the failure:
    an empty object would suggest a contract the consumer has to know about
    for nothing.
    """
    error: dict[str, object] = {"code": code, "message": message}
    if details:
        error["details"] = dict(details)
    return {"success": False, "data": None, "error": error}
