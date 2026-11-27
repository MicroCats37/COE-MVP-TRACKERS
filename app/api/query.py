"""The validation of the query of a route.

The platform of Nest refuses a query parameter that the route does not
declare, and the console of the COE refuses it too: a parameter that nobody
declared is a parameter that nobody reads, and a request that carries one is
a request that asked for something the answer does not hold.

The whitelist is written **per route**: it names the parameters that the
route declares and nothing else.
"""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import Request

from app.errors import InvalidRequestError

__all__ = ["enforce_query_whitelist"]


def enforce_query_whitelist(request: Request, allowed: Iterable[str]) -> None:
    """Refuses the query parameters that the route does not declare.

    The refusal names the parameters that are not allowed, so the consumer
    does not have to guess which one of them the route rejected.
    """
    permitted = set(allowed)
    unknown = sorted({name for name in request.query_params if name not in permitted})
    if not unknown:
        return
    raise InvalidRequestError(
        "The query carries parameters that the route does not declare: " + ", ".join(unknown) + ".",
        details={"unknown": unknown, "allowed": sorted(permitted)},
    )
