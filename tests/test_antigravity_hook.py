from __future__ import annotations

from pathlib import Path

import pytest

from goalanchor._antigravity import grants
from goalanchor._antigravity.hook import decide_pre_tool_use


@pytest.fixture
def grant_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / ".goalanchor" / "antigravity" / "grants.sqlite3"
    monkeypatch.setenv("GOALANCHOR_ANTIGRAVITY_GRANTS", str(path))
    monkeypatch.setenv("GOALANCHOR_ANTIGRAVITY_ROOT", str(tmp_path))
    return tmp_path


def _event(tool: str, args: dict | None = None) -> dict:
    return {
        "hookEventName": "PreToolUse",
        "conversationId": "conv-1",
        "modelName": "model-1",
        "cwd": ".",
        "toolCall": {"id": "t1", "name": tool, "args": args or {}},
    }


def test_read_only_and_unknown_tools_are_not_blocked(grant_root: Path) -> None:
    assert decide_pre_tool_use(_event("view_file", {"path": "x"}), enforcement="enforce", root=grant_root) == {
        "decision": "allow"
    }
    assert decide_pre_tool_use(_event("future_tool"), enforcement="enforce", root=grant_root) == {
        "decision": "allow"
    }


def test_audit_mode_allows_mutation_without_grant(grant_root: Path) -> None:
    result = decide_pre_tool_use(
        _event("run_command", {"CommandLine": "echo ok"}),
        enforcement="audit",
        root=grant_root,
    )
    assert result["decision"] == "allow"


def test_enforce_denies_without_grant_and_consumes_exact_grant(grant_root: Path) -> None:
    event = _event("run_command", {"CommandLine": "echo ok"})
    denied = decide_pre_tool_use(event, enforcement="enforce", root=grant_root)
    assert denied["decision"] == "deny"

    grants.issue(
        "conv-1",
        "model-1",
        [{"tool": "run_command", "input": {"CommandLine": "echo ok"}}],
        root=grant_root,
    )
    allowed = decide_pre_tool_use(event, enforcement="enforce", root=grant_root)
    assert allowed["decision"] == "allow"
    again = decide_pre_tool_use(event, enforcement="enforce", root=grant_root)
    assert again["decision"] == "deny"


def test_grant_is_bound_to_conversation_and_model(grant_root: Path) -> None:
    grants.issue(
        "conv-1",
        "model-1",
        [{"tool": "run_command", "input": {"CommandLine": "echo ok"}}],
        root=grant_root,
    )
    other_model = _event("run_command", {"CommandLine": "echo ok"})
    other_model["modelName"] = "model-2"
    assert decide_pre_tool_use(other_model, enforcement="enforce", root=grant_root)["decision"] == "deny"

    other_conversation = _event("run_command", {"CommandLine": "echo ok"})
    other_conversation["conversationId"] = "conv-2"
    assert (
        decide_pre_tool_use(other_conversation, enforcement="enforce", root=grant_root)["decision"]
        == "deny"
    )


def test_missing_identity_fails_closed_for_mutation(grant_root: Path) -> None:
    event = _event("run_command", {"CommandLine": "echo ok"})
    event.pop("conversationId")
    assert decide_pre_tool_use(event, enforcement="enforce", root=grant_root)["decision"] == "deny"
    event = _event("run_command", {"CommandLine": "echo ok"})
    event.pop("modelName")
    assert decide_pre_tool_use(event, enforcement="enforce", root=grant_root)["decision"] == "deny"
