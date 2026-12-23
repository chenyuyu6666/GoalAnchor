"""The shared grant store both sides of a gate agree on.

The issuer (the MCP server) hashes a Python object; the gate receives the
host's tool input as JSON text and parses it back.  JSON has one number type,
so a float with no fraction arrives at the gate as an integer - and the two
would hash to different signatures, so a grant that was issued for an exact
operation could never be consumed.
"""

from __future__ import annotations

from pathlib import Path

from goalanchor._grants import consume, issue, peek, signature


def test_a_whole_float_and_the_same_integer_hash_alike() -> None:
    """The two shapes the same operation arrives in must hash the same."""

    assert signature("bash", {"command": "ls", "timeout": 30.0}) == signature(
        "bash", {"command": "ls", "timeout": 30}
    )


def test_the_canonical_form_reaches_into_nested_values() -> None:
    assert signature("bash", {"args": [1.0, {"n": 2.0}]}) == signature(
        "bash", {"args": [1, {"n": 2}]}
    )


def test_a_boolean_is_not_an_integer() -> None:
    """``True`` and ``1`` are different operations."""

    assert signature("bash", {"flag": True}) != signature("bash", {"flag": 1})


def test_a_large_float_keeps_its_float_form() -> None:
    """A float too large to be an exact integer stays a float.

    JSON writes it in exponent notation on both sides, so folding it into an
    integer would not help and could lose the value.
    """

    assert signature("bash", {"n": 1e20}) == signature("bash", {"n": 1e20})
    assert signature("bash", {"n": 1e20}) != signature("bash", {"n": 10**20})


def test_a_grant_issued_for_a_float_is_consumed_for_the_integer(tmp_path: Path) -> None:
    """The end-to-end case: the gate sees the integer, the issuer the float."""

    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"timeout": 30.0}}])

    assert peek(store, "session-1", "model-1", "bash", {"timeout": 30}) is not None
    assert consume(store, "session-1", "model-1", "bash", {"timeout": 30}) is not None


def test_the_tool_name_is_matched_case_insensitively() -> None:
    """The issuer writes the name of the record, the gate the name of the host.

    The two spell the same tool differently often enough - a record written
    for another host says ``Bash`` where the host says ``bash`` - and a
    grant that cannot be found is a grant that cannot be used.
    """

    assert signature("Bash", {"command": "ls"}) == signature("bash", {"command": "ls"})


def test_a_grant_issued_for_a_mixed_case_tool_is_consumed(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "Bash", "input": {"command": "ls"}}])

    assert consume(store, "session-1", "model-1", "bash", {"command": "ls"}) is not None
