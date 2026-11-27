"""The envelope of the wire.

The frontend reads one shape and the envelope is the Python side of it. The
suite proves the two properties the consumer depends on: `data` is always
there and the details of a failure are absent when there are none.
"""

from __future__ import annotations

from app.presentation.envelope import failure_envelope, success_envelope


def test_a_successful_answer_carries_the_data() -> None:
    """The envelope of a success carries the payload and nothing else."""
    assert success_envelope({"id": "a-tracker"}).model_dump() == {
        "success": True,
        "data": {"id": "a-tracker"},
    }


def test_a_successful_answer_may_carry_no_data() -> None:
    """An absent payload is a null and not a missing key."""
    assert success_envelope(None).model_dump() == {"success": True, "data": None}


def test_a_failure_carries_no_data() -> None:
    """A failure answers with a null data and the description of the failure."""
    assert failure_envelope("NOT_FOUND", "The tracker does not exist.") == {
        "success": False,
        "data": None,
        "error": {"code": "NOT_FOUND", "message": "The tracker does not exist."},
    }


def test_the_details_of_a_failure_are_absent_when_there_are_none() -> None:
    """An empty object would suggest a contract the consumer has to know."""
    body = failure_envelope("NOT_FOUND", "The tracker does not exist.", {})

    assert "details" not in body["error"]  # type: ignore[operator]


def test_the_details_of_a_failure_are_kept_when_there_are_some() -> None:
    """The details of a failure name the fields that broke."""
    body = failure_envelope(
        "VALIDATION_ERROR",
        "The request is not valid.",
        {"from": ["is required"]},
    )

    assert body["error"]["details"] == {"from": ["is required"]}  # type: ignore[index]
