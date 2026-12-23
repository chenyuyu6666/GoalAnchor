"""Unit tests for the native WorkBuddy integration.

Everything here runs against a temporary directory.  No host application is
started and nothing is written outside the temporary roots.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from goalanchor import _grants, mcp_server
from goalanchor._workbuddy import cli, hook, install, paths, plugin

CONFIG_DIR_NAME = paths.CONFIG_DIR_NAME
SKILL_ID = "goalanchor"
HOST_NAME = "workbuddy"

#: A complete preflight record with one exact operation the gate can consume.
PREFLIGHT_RECORD = {
    "contract": {
        "task_objective": "修复登录超时并交付",
        "constraints": ["保留 API"],
        "acceptance_criteria": ["登录回归通过"],
        "current_blocking_uncertainty": None,
        "stage": "PLAN",
        "deliverables": ["修复与测试"],
    },
    "work_items": [{
        "item_id": "W1", "issue": "登录超时", "input_evidence": ["E1"],
        "action": "修改超时", "expected_decision_impact": "完成回归",
        "exit_criterion": "登录回归通过", "expected_result": "登录成功",
        "decision_link": "交付修复",
        "assumptions": [], "assumptions_verified": False, "unverified_patch_refs": [],
    }],
    "structure_review": {},
    "verify": {
        "verification_object": "登录修复", "decision_significance": "决定是否交付",
        "exit_criterion": "固定回归用例全部通过", "observable": True, "finite": True,
    },
    "execute": {
        "plan_state": "VERIFY", "verify_passed": True, "constraints_acknowledged": True,
        "change_scope": "登录超时", "recovery_path": "恢复原修改",
    },
    "operations": [{"tool": "Bash", "input": {"command": "echo ok"}}],
}


def _preflight(arguments: dict[str, Any]) -> dict[str, Any]:
    """Call goalanchor_preflight through the MCP server and decode the answer."""

    response = mcp_server.handle({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "goalanchor_preflight", "arguments": arguments},
    })
    assert response is not None
    result = response["result"]
    text = result["content"][0]["text"]
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = {"error": text}
    return {"payload": payload, "is_error": result["isError"]}


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Return a temporary home and project root with a clean environment."""

    for name in (
        "CODEBUDDY_CONFIG_DIR",
        "WORKBUDDY_CONFIG_DIR",
        "GOALANCHOR_HOST",
        "GOALANCHOR_WORKBUDDY_GRANTS",
        "GOALANCHOR_WORKBUDDY_ROOT",
        "GOALANCHOR_WORKBUDDY_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    (project / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    return home, project


def _event(tool: str, tool_input: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "session_id": "session-1",
        "transcript_path": "/tmp/transcript.jsonl",
        "cwd": ".",
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input if tool_input is not None else {},
        "call_id": "call-1",
        "tool_use_id": "use-1",
    }
    event.update(extra)
    return event


def _store(project: Path) -> Path:
    return paths.default_grants_path(project)


def _run_hook(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    event: dict[str, Any],
    argv: list[str] | None = None,
) -> tuple[int, dict[str, Any], str]:
    """Run the hook against one event and return its exit code and output."""

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    code = hook.main(argv if argv is not None else [])
    captured = capsys.readouterr()
    return code, json.loads(captured.out), captured.out


# --------------------------------------------------------------------------
# hook decision table
# --------------------------------------------------------------------------


def test_read_only_tools_are_never_blocked(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    for tool in ("Read", "Glob", "Grep", "LS", "WebFetch", "WebSearch", "Task"):
        result = hook.decide_pre_tool_use(
            _event(tool, {"file_path": "a.txt"}), enforcement="enforce", root=project
        )
        assert result["allowed"] is True, tool
        assert result["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_read_only_mcp_tools_and_the_grant_issuer_are_never_blocked(
    workspace: tuple[Path, Path],
) -> None:
    _home, project = workspace
    for tool in ("mcp__magpie__web_search", "mcp__goalanchor__goalanchor_preflight"):
        result = hook.decide_pre_tool_use(
            _event(tool, {"query": "x"}), enforcement="enforce", root=project
        )
        assert result["allowed"] is True, tool


def test_unknown_tools_are_left_to_the_host(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    result = hook.decide_pre_tool_use(
        _event("SomeFutureTool", {}), enforcement="enforce", root=project
    )
    assert result["allowed"] is True


def test_the_power_shell_tool_is_gated(workspace: tuple[Path, Path]) -> None:
    """WorkBuddy lists PowerShell among its own mutating tool names."""

    _home, project = workspace
    assert hook.classify_tool("PowerShell") == "mutating"
    assert re.match(plugin.DEFAULT_MATCHER, "PowerShell")
    result = hook.decide_pre_tool_use(
        _event("PowerShell", {"command": "Get-ChildItem"}), enforcement="enforce", root=project
    )
    assert result["allowed"] is False


def test_mutation_is_denied_without_a_grant(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
    )
    assert result["allowed"] is False
    assert result["blocking"] is True
    assert result["blockSource"] == "json"
    assert result["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "grant" in result["message"].lower()


def test_a_grant_is_consumed_exactly_once(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    event = _event("Write", {"file_path": "a.txt", "content": "x"})
    _grants.issue(
        _store(project),
        "session-1",
        "*",
        [{"tool": "Write", "input": {"file_path": "a.txt", "content": "x"}}],
    )
    first = hook.decide_pre_tool_use(event, enforcement="enforce", root=project)
    assert first["allowed"] is True
    second = hook.decide_pre_tool_use(event, enforcement="enforce", root=project)
    assert second["allowed"] is False


def test_a_grant_is_bound_to_its_session(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    _grants.issue(
        _store(project),
        "another-session",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )
    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
    )
    assert result["allowed"] is False


def test_audit_mode_allows_a_mutation_and_records_it(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="audit", root=project
    )
    assert result["allowed"] is True
    audit = paths.audit_path(project)
    assert audit.is_file()
    assert '"decision": "allow"' in audit.read_text(encoding="utf-8")


def test_enforcement_off_allows_a_mutation(workspace: tuple[Path, Path]) -> None:
    _home, project = workspace
    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="off", root=project
    )
    assert result["allowed"] is True


def test_an_internal_error_fails_closed_for_a_mutation(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _home, project = workspace
    # The gate only reads stores that exist, so the store has to be there for
    # the read to fail in the first place.
    store = _store(project)
    store.parent.mkdir(parents=True, exist_ok=True)
    store.touch()

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("grant store is unreadable")

    monkeypatch.setattr(hook, "_consume", boom)
    code, payload, raw = _run_hook(
        monkeypatch,
        capsys,
        _event("Edit", {"file_path": "a.txt"}, cwd=str(project)),
        ["--enforcement", "enforce"],
    )
    assert code == 0
    assert payload["allowed"] is False
    assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "failed closed" in payload["message"]
    assert raw.count("\n") == 1


def test_the_hook_writes_exactly_one_json_object(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _home, project = workspace
    code, payload, raw = _run_hook(monkeypatch, capsys, _event("Read", {"file_path": "a.txt"}))
    assert code == 0
    assert raw.endswith("\n")
    assert len(raw.strip().splitlines()) == 1
    assert payload["allowed"] is True


def test_a_malformed_event_never_prints_a_partial_object(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    code = hook.main([])
    raw = capsys.readouterr().out
    assert code == 0
    assert json.loads(raw) == {}


def test_the_hook_ignores_other_events(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    event = _event("Bash", {"command": "echo ok"})
    event["hook_event_name"] = "PostToolUse"
    code, payload, _raw = _run_hook(monkeypatch, capsys, event)
    assert code == 0
    assert payload == {}


# --------------------------------------------------------------------------
# settings.json merge
# --------------------------------------------------------------------------


def _hook_command() -> str:
    return f'"C:/plugin/scripts/{paths.MARKER}-hook.cmd"'


def test_merge_hooks_preserves_other_keys_and_other_events() -> None:
    current = {
        "model": "some-model",
        "permissions": {"allow": ["Read"]},
        "hooks": {
            "PostToolUse": [
                {"matcher": ".*", "hooks": [{"type": "command", "command": "other-tool"}]}
            ],
            "PreToolUse": [
                {"matcher": "^Bash$", "hooks": [{"type": "command", "command": "other-tool"}]}
            ],
        },
    }
    merged = install.merge_hooks(current, plugin.hook_events(plugin.hooks_config(_hook_command())))
    assert merged["model"] == "some-model"
    assert merged["permissions"] == {"allow": ["Read"]}
    assert merged["hooks"]["PostToolUse"] == current["hooks"]["PostToolUse"]
    assert merged["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "other-tool"
    assert len(merged["hooks"]["PreToolUse"]) == 2


def test_merge_hooks_replaces_only_the_goalanchor_entries() -> None:
    command = f'"C:/plugin/scripts/{paths.MARKER}-hook.cmd"'
    current = {
        "hooks": {
            "PreToolUse": [
                {"matcher": "^Bash$", "hooks": [{"type": "command", "command": command}]},
                {"matcher": "^Edit$", "hooks": [{"type": "command", "command": "keep-me"}]},
            ]
        }
    }
    merged = install.merge_hooks(current, plugin.hook_events(plugin.hooks_config(command)))
    commands = [
        hook["command"] for entry in merged["hooks"]["PreToolUse"] for hook in entry["hooks"]
    ]
    assert commands.count(command) == 1
    assert "keep-me" in commands


def test_merge_hooks_rejects_a_non_object_hooks_value() -> None:
    with pytest.raises(ValueError):
        install.merge_hooks({"hooks": []}, plugin.hook_events(plugin.hooks_config(_hook_command())))


# --------------------------------------------------------------------------
# plugin manifest
# --------------------------------------------------------------------------


def test_the_plugin_manifest_follows_the_agent_plugins_schema() -> None:
    value = plugin.manifest()
    assert value["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    assert value["name"] == "goalanchor"
    assert re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,62}[a-z0-9])?", value["name"])
    assert ".." not in value["name"]
    assert "--" not in value["name"]
    assert isinstance(value["version"], str) and value["version"]
    assert isinstance(value["description"], str) and value["description"]
    assert set(value["author"]) <= {"name", "email", "url"}
    assert all(isinstance(item, str) for item in value["keywords"])
    # The gate is registered in settings.json only.  A second declaration in
    # the package would run the gate twice once the host registers the plugin.
    assert "hooks" not in value
    assert "components" not in value
    assert value["skills"] == ["./skills/goalanchor"]


def test_the_plugin_hook_file_uses_the_host_shape() -> None:
    value = plugin.hooks_config("run-me", matcher="^Bash$", timeout=30)
    assert set(value) == {"hooks"}
    entry = value["hooks"]["PreToolUse"][0]
    assert entry["matcher"] == "^Bash$"
    assert entry["hooks"] == [{"type": "command", "command": "run-me", "timeout": 30}]


def test_the_plugin_mcp_declaration_follows_the_agent_plugins_schema() -> None:
    value = plugin.mcp_config("python", env={"PYTHONPATH": "/src"})
    assert set(value) == {"$schema", "mcpServers"}
    assert value["$schema"] == "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
    server = value["mcpServers"]["goalanchor"]
    assert server["type"] == "stdio"
    assert set(server) <= {"type", "command", "args", "env", "cwd"}
    assert server["command"] == "python"
    assert server["env"] == {"PYTHONPATH": "/src"}
    assert re.match(r"^(\./|\$\{PLUGIN_(ROOT|DATA)\}(/|$))", server["cwd"])


def test_the_plugin_directory_is_written_the_way_the_host_reads_it(
    workspace: tuple[Path, Path],
) -> None:
    _home, project = workspace
    plugin_dir = project / "plugins" / "goalanchor"
    report = plugin.write_plugin(
        plugin_dir,
        python=sys.executable,
        source_root=project,
        project=project,
        skill_source=None,
    )
    assert (plugin_dir / ".codebuddy-plugin" / "plugin.json").is_file()
    manifest = json.loads((plugin_dir / ".codebuddy-plugin" / "plugin.json").read_text("utf-8"))
    assert manifest["name"] == "goalanchor"
    # The package ships no hook declaration; settings.json owns the gate.
    assert not (plugin_dir / "hooks" / "hooks.json").exists()
    assert "hooks" not in manifest
    assert "components" not in manifest
    assert report["skill_copied"] is False
    # The package carries no launcher either: the gate runs from the launcher
    # outside the package, which a host plugin manager may remove.
    assert not (plugin_dir / "scripts" / plugin.hook_script_name()).exists()
    assert not (plugin_dir / "scripts" / plugin.mcp_script_name()).exists()
    # And no MCP declaration: it would name the bare interpreter without the
    # module argument (the server would never start) and pin the server to
    # the package directory, where the gate does not look for the store.
    assert not (plugin_dir / "mcp.json").exists()


def test_the_report_lists_the_stores_the_gate_reads(
    workspace: tuple[Path, Path],
) -> None:
    """The gate reads every store among its anchors, not one fixed path.

    The report has to name the same files the gate reads, otherwise a user
    cannot tell which store a grant has to be issued into.
    """

    home, project = workspace
    install.install(scope="user", project=project, home=home)

    store = paths.default_grants_path(project)
    _grants.issue(store, "session-1", "model-1", [{"tool": "Bash", "input": {"command": "ls"}}])

    report = install.verify(scope="user", project=project, home=home)
    assert str(store) in report["grant_stores_read"]
    # Only stores that exist are listed: a store that does not exist cannot
    # hold a grant, and the gate never creates one.
    assert all(Path(path).is_file() for path in report["grant_stores_read"])


def test_install_rewrites_the_launcher_when_the_enforcement_mode_changes(
    workspace: tuple[Path, Path],
) -> None:
    """The documented rollout starts in audit mode and switches to enforce.

    The launcher carries the mode, so an installer that only writes it once
    would keep the mode of the first install for ever.
    """

    home, project = workspace
    install.install(scope="user", project=project, home=home, enforcement="audit")
    launcher = home / CONFIG_DIR_NAME / "goalanchor" / plugin.hook_script_name()
    assert "--enforcement audit" in launcher.read_text(encoding="utf-8")
    # The host never reports the mode, so ``verify`` has to read it back from
    # the launcher the host actually runs.
    report = install.verify(scope="user", project=project, home=home)
    assert report["enforcement"] == "audit"

    install.install(scope="user", project=project, home=home, enforcement="enforce")
    assert "--enforcement enforce" in launcher.read_text(encoding="utf-8")
    report = install.verify(scope="user", project=project, home=home)
    assert report["enforcement"] == "enforce"


def test_the_launcher_does_not_pin_the_install_time_project(
    workspace: tuple[Path, Path],
) -> None:
    """One user scope installation has to serve every project.

    The grant store the MCP server writes to is the one below the project
    the session runs in, so a launcher that pinned the install-time project
    would make the gate read a store the grants are never written to.
    """

    home, project = workspace
    install.install(scope="user", project=project, home=home, enforcement="enforce")

    body = (home / CONFIG_DIR_NAME / "goalanchor" / plugin.hook_script_name()).read_text(
        encoding="utf-8"
    )
    assert "GOALANCHOR_WORKBUDDY_ROOT" not in body
    assert "GOALANCHOR_WORKBUDDY_GRANTS" not in body
    assert str(paths.default_grants_path(project)) not in body


def test_the_launcher_names_neither_the_install_time_project_nor_its_interpreter(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The launcher pins the enforcement mode and nothing else.

    A launcher that names the install-time project puts that checkout on the
    import path, so the gate may run whatever GoalAnchor package that
    checkout carries - or fail to start when the checkout is gone.  An
    interpreter inside the checkout fails the same way.
    """

    home, project = workspace
    # The installer may well run from the virtual environment of the project
    # it installs from.
    inside = project / ".venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(sys, "executable", str(inside))

    install.install(scope="user", project=project, home=home, enforcement="enforce")

    body = (home / CONFIG_DIR_NAME / "goalanchor" / plugin.hook_script_name()).read_text(
        encoding="utf-8"
    )
    assert str(project) not in body
    assert str(inside) not in body


def test_the_gate_reads_the_grant_store_of_the_project_the_session_runs_in(
    workspace: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The store is resolved from the ``cwd`` of the event, not from the
    project the installer ran in."""

    home, project = workspace
    other = tmp_path / "other"
    other.mkdir()
    (other / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    _grants.issue(
        paths.default_grants_path(other),
        "session-1",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )
    event = _event("Bash", {"command": "echo ok"}, cwd=str(other))

    _code, payload, _out = _run_hook(monkeypatch, capsys, event, ["--enforcement", "enforce"])

    assert payload["allowed"] is True
    assert payload["hookSpecificOutput"]["permissionDecision"] == "allow"


def test_a_grant_bound_to_a_model_is_consumable_when_the_host_reports_none(
    workspace: tuple[Path, Path],
) -> None:
    """WorkBuddy does not report the model.

    The gate must not reject a grant because of a binding it cannot see: an
    agent that bound the grant to its own model would be denied for ever.
    """

    _home, project = workspace
    _grants.issue(
        _store(project),
        "session-1",
        "claude-sonnet-5-5",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )

    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
    )

    assert result["allowed"] is True


def test_a_grant_bound_to_another_session_is_not_consumable(
    workspace: tuple[Path, Path],
) -> None:
    """The session binding still holds when the model binding does not."""

    _home, project = workspace
    _grants.issue(
        _store(project),
        "another-session",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )

    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
    )

    assert result["allowed"] is False


def test_an_mcp_tool_that_chains_an_action_is_not_read_only(
    workspace: tuple[Path, Path],
) -> None:
    """The read-only verdict comes from the name, so the name has to be read
    carefully: "search_replace" changes the workspace."""

    _home, project = workspace
    for name in (
        "mcp__magpie__web_search",
        "mcp__magpie__get_user_profile",
        "mcp__magpie__get_file_contents",
    ):
        assert hook.classify_tool(name) == "read_only", name
    for name in (
        "mcp__magpie__search_replace",
        "mcp__magpie__web_write",
        "mcp__magpie__read_write",
        "mcp__magpie__list_files_and_remove",
        "mcp__magpie__search_and_replace",
    ):
        assert hook.classify_tool(name) == "mutating", name
    result = hook.decide_pre_tool_use(
        _event("mcp__magpie__search_and_replace", {"query": "x"}),
        enforcement="enforce",
        root=project,
    )
    assert result["allowed"] is False


def test_the_issuer_and_the_gate_agree_on_a_pinned_grant_store(
    workspace: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An override that only the gate honours guarantees a mismatch."""

    home, project = workspace
    pinned = tmp_path / "pinned.sqlite3"
    monkeypatch.setenv("GOALANCHOR_WORKBUDDY_GRANTS", str(pinned))

    assert _grants.host_store_path(HOST_NAME) == pinned
    assert paths.store_path(project) == pinned

    _grants.issue(
        pinned,
        "session-1",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )
    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
    )

    assert result["allowed"] is True


def test_audit_mode_tells_a_covered_operation_from_an_uncovered_one(
    workspace: tuple[Path, Path],
) -> None:
    """Audit mode exists to answer exactly that question."""

    _home, project = workspace
    _grants.issue(
        _store(project),
        "session-1",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )

    covered = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="audit", root=project
    )
    uncovered = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo other"}), enforcement="audit", root=project
    )

    assert covered["allowed"] is True
    assert uncovered["allowed"] is True
    records = [
        json.loads(line)
        for line in (project / ".goalanchor" / HOST_NAME / "audit.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    reasons = [record["reason"] for record in records]
    assert any("covers this operation" in reason for reason in reasons)
    assert any("no one-time grant covers" in reason for reason in reasons)
    # Audit mode observes the grant, it does not consume it.
    assert (
        hook.decide_pre_tool_use(
            _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
        )["allowed"]
        is True
    )


def test_an_upgraded_package_loses_the_launchers_it_no_longer_owns(
    workspace: tuple[Path, Path],
) -> None:
    """A package written before the fix still carries the stale launcher."""

    home, project = workspace
    plugin_dir = paths.plugin_root("user", project=project, home=home)
    stale = plugin_dir / "scripts" / plugin.hook_script_name()
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("@echo off\nrem stale launcher\n", encoding="utf-8")

    install.install(scope="user", project=project, home=home)

    assert not stale.exists()
    assert not (plugin_dir / "scripts").exists()


def test_the_launcher_is_written_atomically_and_keeps_a_backup(
    workspace: tuple[Path, Path],
) -> None:
    home, project = workspace
    install.install(scope="user", project=project, home=home, enforcement="audit")
    launcher = home / CONFIG_DIR_NAME / "goalanchor" / plugin.hook_script_name()

    install.install(scope="user", project=project, home=home, enforcement="enforce")

    assert "--enforcement enforce" in launcher.read_text(encoding="utf-8")
    assert launcher.with_name(launcher.name + ".bak").is_file()
    assert not launcher.with_name(launcher.name + ".tmp").exists()


def test_the_user_scope_launcher_does_not_depend_on_a_project(
    workspace: tuple[Path, Path],
) -> None:
    """A project that is moved or deleted must not break the gate."""

    home, project = workspace
    venv = project / ".venv" / "Scripts" / "python.exe"
    venv.parent.mkdir(parents=True, exist_ok=True)
    venv.write_text("", encoding="utf-8")

    install.install(scope="user", project=project, home=home, enforcement="enforce")

    body = (home / CONFIG_DIR_NAME / "goalanchor" / plugin.hook_script_name()).read_text(
        encoding="utf-8"
    )
    assert str(venv) not in body


def test_uninstall_dry_run_does_not_claim_it_removed_anything(
    workspace: tuple[Path, Path],
) -> None:
    home, project = workspace
    install.install(scope="user", project=project, home=home)
    launcher = home / CONFIG_DIR_NAME / "goalanchor" / plugin.hook_script_name()

    report = install.uninstall(scope="user", project=project, home=home, dry_run=True)

    assert launcher.is_file()
    assert report["hook_launcher"]["removed"] is False
    assert report["hook_launcher"]["would_remove"] is True
    assert report["plugin"]["removed"] is False
    assert report["plugin"]["would_remove"] is True


def test_verify_does_not_report_a_hook_file_that_is_never_written(
    workspace: tuple[Path, Path],
) -> None:
    home, project = workspace
    install.install(scope="user", project=project, home=home)

    report = install.verify(scope="user", project=project, home=home)

    assert "plugin_hooks" not in report
    assert "plugin_hooks_exists" not in report


def test_the_gate_finds_a_grant_the_mcp_server_wrote_in_another_directory(
    workspace: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The grant is written where the MCP server was started.

    The gate cannot see that directory, so it reads the store of the process
    it runs in as well.  Without that, a host that starts the MCP server
    somewhere else than the session would deny every mutating call.
    """

    _home, project = workspace
    other = tmp_path / "other"
    other.mkdir()
    (other / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    _grants.issue(
        paths.default_grants_path(other),
        "session-1",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )
    # The gate runs in `other`, the session runs in `project`.
    monkeypatch.chdir(other)

    _code, payload, _out = _run_hook(
        monkeypatch,
        capsys,
        _event("Bash", {"command": "echo ok"}, cwd=str(project)),
        ["--enforcement", "enforce"],
    )

    assert payload["allowed"] is True


def test_the_gate_does_not_create_a_grant_store(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The store belongs to the MCP server that issues the grants.

    A store that does not exist cannot hold a grant, so the gate has no
    reason to create one - and creating it would litter the directories the
    host happens to run in.
    """

    _home, project = workspace

    _code, payload, _out = _run_hook(
        monkeypatch,
        capsys,
        _event("Bash", {"command": "echo ok"}, cwd=str(project)),
        ["--enforcement", "enforce"],
    )

    assert payload["allowed"] is False
    assert not paths.default_grants_path(project).exists()


# --------------------------------------------------------------------------
# install / verify / uninstall
# --------------------------------------------------------------------------


def test_install_dry_run_writes_nothing(workspace: tuple[Path, Path]) -> None:
    home, project = workspace
    report = install.install(scope="user", project=project, home=home, dry_run=True)
    assert report["dry_run"] is True
    assert not (home / CONFIG_DIR_NAME / "settings.json").exists()
    assert not (home / CONFIG_DIR_NAME / "plugins").exists()
    assert not (home / CONFIG_DIR_NAME / "skills").exists()


def test_install_writes_the_settings_hook_and_is_idempotent(
    workspace: tuple[Path, Path],
) -> None:
    home, project = workspace
    install.install(scope="user", project=project, home=home, enforcement="enforce")
    settings = home / CONFIG_DIR_NAME / "settings.json"
    assert settings.is_file()
    first = settings.read_text(encoding="utf-8")
    payload = json.loads(first)
    assert len(payload["hooks"]["PreToolUse"]) == 1
    command = payload["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert paths.MARKER in command
    assert payload["hooks"]["PreToolUse"][0]["matcher"] == plugin.DEFAULT_MATCHER

    install.install(scope="user", project=project, home=home, enforcement="enforce")
    assert settings.read_text(encoding="utf-8") == first


def test_install_keeps_the_other_settings_entries(workspace: tuple[Path, Path]) -> None:
    home, project = workspace
    settings = home / CONFIG_DIR_NAME / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(
        json.dumps(
            {
                "model": "keep-me",
                "hooks": {
                    "PostToolUse": [
                        {"matcher": ".*", "hooks": [{"type": "command", "command": "other"}]}
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    install.install(scope="user", project=project, home=home)
    payload = json.loads(settings.read_text(encoding="utf-8"))
    assert payload["model"] == "keep-me"
    assert payload["hooks"]["PostToolUse"][0]["hooks"][0]["command"] == "other"
    assert len(payload["hooks"]["PreToolUse"]) == 1


def test_install_without_the_plugin_still_writes_a_runnable_launcher(
    workspace: tuple[Path, Path],
) -> None:
    """The settings.json command must name a script that exists.

    The host fails the spawn when the command is missing and then blocks
    every mutating tool call, so the launcher is written even when the
    plugin package itself is skipped.
    """

    home, project = workspace
    install.install(
        scope="user",
        project=project,
        home=home,
        enforcement="enforce",
        with_plugin=False,
        skill_scopes=("user",),
        with_mcp=False,
    )
    settings = home / CONFIG_DIR_NAME / "settings.json"
    payload = json.loads(settings.read_text(encoding="utf-8"))
    command = payload["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert Path(command.strip('"')).is_file()


def test_the_user_config_root_follows_only_the_host_environment(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The runtime ignores CODEBUDDY_CONFIG_DIR for this product."""

    home, _project = workspace
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CODEBUDDY_CONFIG_DIR", str(home / "codebuddy"))
    assert paths.user_config_root() == home / CONFIG_DIR_NAME
    monkeypatch.setenv("WORKBUDDY_CONFIG_DIR", str(home / "workbuddy"))
    assert paths.user_config_root() == home / "workbuddy"


def test_install_places_the_skill_in_the_native_roots(workspace: tuple[Path, Path]) -> None:
    home, project = workspace
    install.install(scope="user", project=project, home=home)
    user_skill = home / CONFIG_DIR_NAME / "skills" / SKILL_ID / "SKILL.md"
    project_skill = project / CONFIG_DIR_NAME / "skills" / SKILL_ID / "SKILL.md"
    assert user_skill.is_file()
    assert project_skill.is_file()
    assert "name: goalanchor" in user_skill.read_text(encoding="utf-8")


def test_install_registers_the_mcp_server_and_keeps_other_servers(
    workspace: tuple[Path, Path],
) -> None:
    home, project = workspace
    mcp = home / CONFIG_DIR_NAME / "mcp.json"
    mcp.parent.mkdir(parents=True, exist_ok=True)
    mcp.write_text(
        json.dumps({"mcpServers": {"magpie": {"type": "http", "url": "http://127.0.0.1/hub"}}}),
        encoding="utf-8",
    )
    install.install(scope="user", project=project, home=home)
    payload = json.loads(mcp.read_text(encoding="utf-8"))
    assert set(payload["mcpServers"]) == {"magpie", "goalanchor"}
    assert payload["mcpServers"]["magpie"]["url"] == "http://127.0.0.1/hub"
    assert payload["mcpServers"]["goalanchor"]["args"] == ["-m", "goalanchor.mcp_server"]


def test_install_refuses_to_write_through_a_symlinked_skill_destination(
    workspace: tuple[Path, Path],
) -> None:
    home, project = workspace
    shared = home / "shared-library" / SKILL_ID
    shutil.copytree(Path(__file__).resolve().parents[1] / "skills" / SKILL_ID, shared)
    (shared / "shared-marker.txt").write_text("shared", encoding="utf-8")
    link = home / CONFIG_DIR_NAME / "skills" / SKILL_ID
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(shared, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not allow directory symlinks")

    with pytest.raises(FileExistsError, match="symlink"):
        install.install(scope="user", project=project, home=home, skill_scopes=("user",))

    assert link.is_symlink()
    assert (shared / "shared-marker.txt").is_file()


def test_verify_reports_the_installed_state(workspace: tuple[Path, Path]) -> None:
    home, project = workspace
    install.install(scope="user", project=project, home=home)
    report = install.verify(scope="user", project=project, home=home)
    assert report["ok"] is True
    assert report["goalanchor_hook_entries"] == 1
    assert report["manifest"]["name"] == "goalanchor"
    assert report["plugin_skill_exists"] is True


def test_uninstall_removes_only_the_goalanchor_entries(workspace: tuple[Path, Path]) -> None:
    home, project = workspace
    settings = home / CONFIG_DIR_NAME / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(
        json.dumps(
            {
                "model": "keep-me",
                "hooks": {
                    "PostToolUse": [
                        {"matcher": ".*", "hooks": [{"type": "command", "command": "other"}]}
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    install.install(scope="user", project=project, home=home)
    install.uninstall(scope="user", project=project, home=home)
    payload = json.loads(settings.read_text(encoding="utf-8"))
    assert payload["model"] == "keep-me"
    assert payload["hooks"]["PostToolUse"][0]["hooks"][0]["command"] == "other"
    assert "PreToolUse" not in payload.get("hooks", {})


def test_uninstall_removes_the_mcp_server_from_both_scopes(
    workspace: tuple[Path, Path],
) -> None:
    """The MCP server is registered in one scope but removed from both."""

    home, project = workspace
    install.install(scope="user", project=project, home=home, mcp_scope="project")
    project_mcp = project / CONFIG_DIR_NAME / "mcp.json"
    user_mcp = home / CONFIG_DIR_NAME / "mcp.json"
    assert "goalanchor" in json.loads(project_mcp.read_text(encoding="utf-8"))["mcpServers"]
    install.uninstall(scope="user", project=project, home=home)
    assert "goalanchor" not in json.loads(project_mcp.read_text(encoding="utf-8"))["mcpServers"]
    assert not user_mcp.exists() or "goalanchor" not in json.loads(
        user_mcp.read_text(encoding="utf-8")
    ).get("mcpServers", {})


def test_uninstall_refuses_a_foreign_plugin_directory(workspace: tuple[Path, Path]) -> None:
    home, project = workspace
    foreign = home / CONFIG_DIR_NAME / "plugins" / "goalanchor" / ".codebuddy-plugin"
    foreign.mkdir(parents=True)
    (foreign / "plugin.json").write_text(json.dumps({"name": "someone-else"}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a GoalAnchor plugin"):
        install.uninstall(scope="user", project=project, home=home)


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------


def test_the_default_scope_is_the_user_scope(
    workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The host reads hooks from the user scope, so the default install must land there.

    A project-scope install is not what the host loads, and the CLI's own
    ``verify``/``uninstall`` have to look at the same scope the install wrote.
    """

    home, project = workspace
    code = cli.main(["install", "--project-root", str(project), "--home", str(home)])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == "user"
    document = json.loads(paths.settings_path(scope="user", home=home).read_text(encoding="utf-8"))
    assert "PreToolUse" in document["hooks"]

    code = cli.main(["verify", "--project-root", str(project), "--home", str(home)])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    code = cli.main(["uninstall", "--project-root", str(project), "--home", str(home)])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["scope"] == "user"


def test_the_cli_installs_and_verifies(workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    home, project = workspace
    code = cli.main(
        ["install", "--scope", "user", "--project-root", str(project), "--home", str(home)]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["scope"] == "user"

    code = cli.main(
        ["verify", "--scope", "user", "--project-root", str(project), "--home", str(home)]
    )
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["ok"] is True


def test_the_cli_reports_a_missing_install(
    workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    home, project = workspace
    code = cli.main(
        ["verify", "--scope", "user", "--project-root", str(project), "--home", str(home)]
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_the_cli_reports_a_refused_symlink(workspace: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    home, project = workspace
    shared = home / "shared-library" / SKILL_ID
    shutil.copytree(Path(__file__).resolve().parents[1] / "skills" / SKILL_ID, shared)
    link = home / CONFIG_DIR_NAME / "skills" / SKILL_ID
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(shared, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not allow directory symlinks")
    code = cli.main(
        ["install", "--scope", "user", "--project-root", str(project), "--home", str(home)]
    )
    assert code == 2
    assert "symlink" in capsys.readouterr().err


def test_the_hook_module_can_be_started_as_a_process(
    workspace: tuple[Path, Path],
) -> None:
    """The runner reads one event on stdin and writes one object on stdout."""

    _home, project = workspace
    event = _event("Bash", {"command": "echo ok"})
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "goalanchor._workbuddy.hook",
            "--enforcement",
            "enforce",
        ],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        cwd=str(project),
        check=False,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["allowed"] is False
    assert result.stderr == ""


# --------------------------------------------------------------------------
# the host that starts the MCP server
# --------------------------------------------------------------------------


def test_the_installed_mcp_entry_names_the_host(
    workspace: tuple[Path, Path],
) -> None:
    """The MCP entry has to say which host starts the server.

    The server writes into the grant store of the host that starts it.
    Without the name it falls back to the default host, the grant lands in
    a store this gate never reads, and every mutating call is denied.
    """

    home, project = workspace
    install.install(scope="user", project=project, home=home)

    payload = json.loads(
        (home / CONFIG_DIR_NAME / "mcp.json").read_text(encoding="utf-8")
    )
    env = payload["mcpServers"]["goalanchor"]["env"]

    assert env["GOALANCHOR_HOST"] == HOST_NAME


def test_the_mcp_server_defaults_to_the_host_of_its_entry(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The agent names no host; the entry of the server names one.

    Without that the grant would be issued into the store of another host
    and the gate would deny the operation it was written for.
    """

    _home, project = workspace
    store = paths.default_grants_path(project)
    monkeypatch.setenv("GOALANCHOR_WORKBUDDY_GRANTS", str(store))
    monkeypatch.setenv("GOALANCHOR_HOST", HOST_NAME)

    answer = _preflight({"conversation_id": "session-1", "record": PREFLIGHT_RECORD})

    assert answer["is_error"] is False
    assert answer["payload"]["passed"] is True
    assert answer["payload"]["host"] == HOST_NAME
    assert store.is_file()
    assert hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="enforce", root=project
    )["allowed"] is True


def test_the_mcp_server_falls_back_to_the_default_host(
    workspace: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing names a host: the default one is used."""

    _home, project = workspace
    monkeypatch.setenv("GOALANCHOR_ANTIGRAVITY_GRANTS", str(tmp_path / "grants.db"))
    monkeypatch.delenv("GOALANCHOR_HOST", raising=False)

    answer = _preflight({"conversation_id": "session-1", "record": PREFLIGHT_RECORD})

    assert answer["is_error"] is False
    assert answer["payload"]["host"] == "antigravity"
    assert (tmp_path / "grants.db").is_file()


def test_an_explicit_host_wins_over_the_environment(
    workspace: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A caller that names a host is never overruled by the environment."""

    _home, project = workspace
    monkeypatch.setenv("GOALANCHOR_ANTIGRAVITY_GRANTS", str(tmp_path / "grants.db"))
    monkeypatch.setenv("GOALANCHOR_HOST", HOST_NAME)

    answer = _preflight({
        "conversation_id": "session-1",
        "host": "antigravity",
        "record": PREFLIGHT_RECORD,
    })

    assert answer["is_error"] is False
    assert answer["payload"]["host"] == "antigravity"


def test_an_unknown_host_is_refused(
    workspace: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A host that has no grant store cannot receive a grant."""

    _home, project = workspace
    monkeypatch.setenv("GOALANCHOR_HOST", "not-a-host")

    answer = _preflight({"conversation_id": "session-1", "record": PREFLIGHT_RECORD})

    assert answer["is_error"] is True
    assert "unknown grant host" in answer["payload"]["error"]


# --------------------------------------------------------------------------
# a gate never creates a store
# --------------------------------------------------------------------------


def test_reading_a_missing_grant_store_does_not_create_it(tmp_path: Path) -> None:
    """A store that does not exist cannot hold a grant.

    Creating one would litter every directory the host happens to run in:
    the gate would leave a database behind in the working directory of a
    process it only wanted to read.
    """

    store = tmp_path / "missing" / "grants.sqlite3"

    assert _grants.peek(store, "session-1", "*", "Bash", {"command": "echo ok"}) is None
    assert _grants.consume(store, "session-1", "*", "Bash", {"command": "echo ok"}) is None
    assert _grants.cleanup(store) == 0

    assert not store.exists()
    assert not store.parent.exists()


def test_the_gate_does_not_materialise_a_pinned_store(
    workspace: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pinned store the gate did not find stays absent."""

    _home, project = workspace
    pinned = tmp_path / "pinned" / "grants.sqlite3"
    monkeypatch.setenv("GOALANCHOR_WORKBUDDY_GRANTS", str(pinned))

    result = hook.decide_pre_tool_use(
        _event("Bash", {"command": "echo ok"}), enforcement="audit", root=project
    )

    assert result["allowed"] is True
    assert not pinned.exists()
    assert not pinned.parent.exists()


def test_an_existing_grant_store_is_still_readable(
    workspace: tuple[Path, Path],
) -> None:
    """The read-only path sees the grants of a store that exists."""

    _home, project = workspace
    store = _store(project)
    _grants.issue(
        store,
        "session-1",
        "*",
        [{"tool": "Bash", "input": {"command": "echo ok"}}],
    )

    peeked = _grants.peek(store, "session-1", "*", "Bash", {"command": "echo ok"})

    assert peeked is not None
    assert peeked["tool"] == "Bash"
    assert _grants.consume(store, "session-1", "*", "Bash", {"command": "echo ok"}) is not None
    assert _grants.consume(store, "session-1", "*", "Bash", {"command": "echo ok"}) is None
