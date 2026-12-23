"""Unit tests for the MiniMax Code native integration.

Everything here runs against a temporary directory: no file of the real
MiniMax Code installation is read or written.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from goalanchor._grants import issue
from goalanchor._minimax_code import cli, hook, install, paths, plugin

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "goalanchor"


def _event(tool: str, tool_input: dict[str, object] | None = None, **extra: object) -> dict[str, object]:
    event: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": tool_input if tool_input is not None else {},
        "tool_use_id": "call_1",
        "session_id": "sess-1",
        "cwd": str(ROOT),
        "model": "model-1",
        "permission_mode": "default",
    }
    event.update(extra)
    return event


def _install(tmp_path: Path, **kwargs: object) -> dict[str, object]:
    options: dict[str, object] = {
        "scope": "user",
        "home": tmp_path / "home",
        "data_dir": tmp_path / "minimax",
        "skill_source": SOURCE,
        "python": sys.executable,
    }
    options.update(kwargs)
    return install.install(**options)  # type: ignore[arg-type]


# --------------------------------------------------------------------------
# tool classification
# --------------------------------------------------------------------------


def test_tool_classification_follows_the_verified_minimax_tool_names() -> None:
    # Native core tools (@mavis/agent-core/dist/tools/builtin-defs.js).
    assert hook.classify("read") == "read-only"
    assert hook.classify("grep") == "read-only"
    assert hook.classify("glob") == "read-only"
    assert hook.classify("bash") == "mutating"
    assert hook.classify("write") == "mutating"
    assert hook.classify("edit") == "mutating"
    # Desktop builtins.
    assert hook.classify("code_review") == "read-only"
    assert hook.classify("web_fetch") == "read-only"
    assert hook.classify("memory") == "mutating"
    assert hook.classify("todowrite") == "mutating"
    # An MCP tool call has to reach goalanchor_preflight, so it is not gated.
    assert hook.classify("mcp__goalanchor__goalanchor_preflight") == "read-only"
    assert hook.requires_grant("mcp__goalanchor__goalanchor_preflight") is False
    assert hook.requires_grant("read") is False
    assert hook.requires_grant("write") is True
    # An MCP tool of another server may change the workspace, so it is gated.
    assert hook.classify("mcp__magpie__web_search") == "read-only"
    assert hook.classify("mcp__magpie__write_file") == "mutating"
    assert hook.requires_grant("mcp__magpie__write_file") is True
    # The generic MCP executor reaches every MCP tool, so it is gated too.
    assert hook.classify("mcp_invoke") == "mutating"
    assert hook.requires_grant("mcp_invoke") is True
    # The gate matches the mutating tools and the MCP calls.
    assert hook.GATE_MATCHER == "bash|edit|memory|todowrite|write|mcp_invoke|mcp__.+"


def test_a_grant_bound_to_another_model_is_not_consumable(tmp_path: Path) -> None:
    """The host reports the model, so the binding holds."""

    store = tmp_path / "grants.sqlite3"
    issue(store, "sess-1", "another-model", [{"tool": "write", "input": {"path": "a.txt"}}])

    decision, _reason = hook.decide(
        _event("write", {"path": "a.txt"}), enforcement="enforce", store_paths=[store]
    )

    assert decision == "deny"


def test_a_grant_bound_to_a_model_is_consumable_when_the_host_reports_none(
    tmp_path: Path,
) -> None:
    """The gate must not reject a grant because of a binding it cannot see."""

    store = tmp_path / "grants.sqlite3"
    issue(store, "sess-1", "some-model", [{"tool": "write", "input": {"path": "a.txt"}}])

    decision, _reason = hook.decide(
        _event("write", {"path": "a.txt"}, model=""), enforcement="enforce", store_paths=[store]
    )

    assert decision == "allow"


def test_an_mcp_tool_that_chains_an_action_is_not_read_only() -> None:
    """The read-only verdict comes from the name, so the name has to be read
    carefully: "search_replace" changes the workspace."""

    for name in ("web_search", "get_user_profile", "get_file_contents"):
        assert hook.classify(f"mcp__magpie__{name}") == "read-only", name
    for name in (
        "search_replace",
        "web_write",
        "read_write",
        "list_files_and_remove",
        "search_and_replace",
    ):
        assert hook.classify(f"mcp__magpie__{name}") == "mutating", name
    assert hook.requires_grant("mcp__magpie__search_replace") is True


def test_audit_mode_tells_a_covered_operation_from_an_uncovered_one(tmp_path: Path) -> None:
    """Audit mode exists to answer exactly that question."""

    store = tmp_path / "grants.sqlite3"
    issue(store, "sess-1", "model-1", [{"tool": "write", "input": {"path": "a.txt"}}])
    audit = tmp_path / "audit.jsonl"

    hook.decide(
        _event("write", {"path": "a.txt"}),
        enforcement="audit",
        store_paths=[store],
        audit_path=audit,
    )
    hook.decide(
        _event("write", {"path": "other.txt"}),
        enforcement="audit",
        store_paths=[store],
        audit_path=audit,
    )

    records = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    reasons = [record["reason"] for record in records]
    assert any("covers this operation" in reason for reason in reasons)
    assert any("no one-time grant covers" in reason for reason in reasons)
    # Audit mode observes the grant, it does not consume it.
    decision, _reason = hook.decide(
        _event("write", {"path": "a.txt"}), enforcement="enforce", store_paths=[store]
    )
    assert decision == "allow"


def test_the_grant_issuer_is_never_gated() -> None:
    """The tool that issues the grants has to reach the MCP server.

    Gating it would block the very call that authorises the next operation,
    so no operation could ever be authorised.
    """

    assert hook.is_exempt("mcp__goalanchor__goalanchor_preflight", {}) is True
    assert hook.is_exempt("mcp_invoke", {"server": "goalanchor"}) is True
    assert hook.is_exempt("mcp_invoke", {"server": "goalanchor", "tool": "goalanchor_gate"}) is True
    assert hook.is_exempt("mcp_invoke", {"name": "goalanchor_preflight"}) is True
    # Another server is not exempt, and a free-text argument that mentions
    # GoalAnchor must not unlock the gate.
    assert hook.is_exempt("mcp_invoke", {"server": "magpie", "tool": "web_search"}) is False
    assert hook.is_exempt("mcp_invoke", {"server": "magpie", "note": "goalanchor"}) is False


def test_an_mcp_tool_call_needs_a_grant(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    call = {"server": "magpie", "tool": "write_file", "arguments": {"path": "a.txt"}}
    event = _event("mcp_invoke", call)

    decision, reason = hook.decide(event, enforcement="enforce", store_paths=[store])

    assert decision == "deny"
    assert "goalanchor_preflight" in (reason or "")

    issue(store, "sess-1", "model-1", [{"tool": "mcp_invoke", "input": call}])
    decision, _reason = hook.decide(event, enforcement="enforce", store_paths=[store])

    assert decision == "allow"


def test_the_gate_defaults_to_audit_mode(tmp_path: Path) -> None:
    """No host rejection has been observed on this host, so the shipped
    default observes instead of blocking."""

    store = tmp_path / "grants.sqlite3"
    event = _event("write", {"path": "a.txt"})

    decision, _reason = hook.decide(event, store_paths=[store])

    assert decision == "allow"
    assert hook._parser().parse_args([]).enforcement == "audit"


def test_read_only_tools_are_never_blocked(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"

    decision, reason = hook.decide(
        _event("read", {"path": "a.txt"}),
        enforcement="enforce",
        store_paths=[store],
    )

    assert decision == "allow"
    assert reason is None


def test_a_mutating_tool_without_a_grant_is_denied_with_the_next_step(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"

    decision, reason = hook.decide(
        _event("write", {"path": "a.txt", "content": "x"}),
        enforcement="enforce",
        store_paths=[store],
    )

    assert decision == "deny"
    assert reason is not None
    assert "goalanchor_preflight" in reason
    assert "write" in reason


def test_a_granted_operation_is_allowed_and_consumed_once(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    operation = {"tool": "write", "input": {"path": "a.txt", "content": "x"}}
    issue(store, "sess-1", "model-1", [operation])
    event = _event("write", {"path": "a.txt", "content": "x"})

    first = hook.decide(event, enforcement="enforce", store_paths=[store])
    second = hook.decide(event, enforcement="enforce", store_paths=[store])

    assert first == ("allow", None)
    assert second[0] == "deny"


def test_the_grant_is_bound_to_the_session_id_and_the_model(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    issue(store, "sess-1", "model-1", [{"tool": "write", "input": {"path": "a.txt"}}])

    wrong_session = hook.decide(
        _event("write", {"path": "a.txt"}, session_id="other"),
        enforcement="enforce",
        store_paths=[store],
    )
    wrong_model = hook.decide(
        _event("write", {"path": "a.txt"}, model="other"),
        enforcement="enforce",
        store_paths=[store],
    )
    right = hook.decide(
        _event("write", {"path": "a.txt"}),
        enforcement="enforce",
        store_paths=[store],
    )

    assert wrong_session[0] == "deny"
    assert wrong_model[0] == "deny"
    assert right[0] == "allow"


def test_the_gate_fails_closed_when_the_grant_store_is_unreadable(tmp_path: Path) -> None:
    broken = tmp_path / "not-a-database"
    broken.write_text("this is not a sqlite file", encoding="utf-8")

    decision, reason = hook.decide(
        _event("bash", {"command": "rm -rf /"}),
        enforcement="enforce",
        store_paths=[broken],
    )

    assert decision == "deny"
    assert reason is not None
    assert "failed closed" in reason


def test_audit_mode_allows_but_records_the_decision(tmp_path: Path) -> None:
    audit = tmp_path / "audit.jsonl"

    decision, _ = hook.decide(
        _event("bash", {"command": "ls"}),
        enforcement="audit",
        store_paths=[tmp_path / "grants.sqlite3"],
        audit_path=audit,
    )

    assert decision == "allow"
    record = json.loads(audit.read_text(encoding="utf-8").splitlines()[0])
    assert record["tool"] == "bash"
    assert record["decision"] == "allow"


def test_the_off_mode_allows_everything(tmp_path: Path) -> None:
    decision, _ = hook.decide(
        _event("bash", {"command": "ls"}),
        enforcement="off",
        store_paths=[tmp_path / "grants.sqlite3"],
    )

    assert decision == "allow"


# --------------------------------------------------------------------------
# the hook process
# --------------------------------------------------------------------------


def _run_hook(event: dict[str, object], home: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = None
    if home is not None:
        env = {"USERPROFILE": str(home), "HOME": str(home), "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [sys.executable, "-m", "goalanchor._minimax_code.hook", "--enforcement", "enforce"],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=False,
        cwd=str(ROOT),
        env=env,
    )


def test_the_hook_writes_exactly_one_legal_json_object_on_stdout(tmp_path: Path) -> None:
    completed = _run_hook(_event("read", {"path": "a.txt"}), home=tmp_path)

    assert completed.returncode == 0
    assert completed.stdout.count("\n") == 1
    assert json.loads(completed.stdout) == {}
    # The payload stays ASCII, so a cp1252 console cannot corrupt it.
    assert completed.stdout.isascii()


def test_the_deny_output_uses_the_minimax_pretooluse_contract(tmp_path: Path) -> None:
    completed = _run_hook(_event("write", {"path": "a.txt"}), home=tmp_path)

    assert completed.returncode == 2
    payload = json.loads(completed.stdout)
    specific = payload["hookSpecificOutput"]
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "deny"
    assert "goalanchor_preflight" in specific["permissionDecisionReason"]
    # The exit-code reason carries the same text, so the block survives a host
    # that only reads stderr.
    assert completed.stderr.strip() == specific["permissionDecisionReason"]


def test_the_session_start_hook_injects_the_goalanchor_context(tmp_path: Path) -> None:
    completed = _run_hook(
        {"hook_event_name": "SessionStart", "session_id": "sess-1", "cwd": str(ROOT)},
        home=tmp_path,
    )

    assert completed.returncode == 0
    payload = json.loads(completed.stdout)
    assert payload["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "goalanchor" in payload["hookSpecificOutput"]["additionalContext"]


def test_the_hook_consumes_a_grant_the_mcp_server_wrote_in_the_home_store(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    store = paths.home_grants_path(home)
    issue(store, "sess-1", "model-1", [{"tool": "write", "input": {"path": "a.txt"}}])

    completed = _run_hook(_event("write", {"path": "a.txt"}), home=home)

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == {}


def test_the_hook_process_fails_closed_on_an_internal_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The runtime reads exit code 2 as a deny; every other non-zero exit code is
    # reported as a hook error and the tool call proceeds.
    def boom(*_args: object, **_kwargs: object) -> Path:
        raise OSError("the grant store path cannot be resolved")

    monkeypatch.setattr(hook.paths, "grants_path", boom)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_event("write", {"path": "a.txt"}))))

    code = hook.main([])

    captured = capsys.readouterr()
    assert code == 2
    payload = json.loads(captured.out)
    assert payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "failed closed" in captured.err


# --------------------------------------------------------------------------
# the user hook file
# --------------------------------------------------------------------------


def test_the_user_hooks_file_has_enabled_and_a_pretooluse_group(tmp_path: Path) -> None:
    _install(tmp_path)

    document = json.loads((tmp_path / "minimax" / "hooks.json").read_text(encoding="utf-8"))

    assert document["enabled"] is True
    groups = document["hooks"]["PreToolUse"]
    assert len(groups) == 1
    assert groups[0]["matcher"] == "bash|edit|memory|todowrite|write|mcp_invoke|mcp__.+"
    handler = groups[0]["hooks"][0]
    assert handler["type"] == "command"
    assert handler["name"] == "goalanchor-gate"
    # The user gate must not point into the plugin package: the host's plugin
    # manager may remove that directory while the user hook file stays.
    assert "goalanchor/hook.py" in handler["command"].replace("\\", "/")
    assert handler["timeout"] <= 10


def test_the_user_gate_launcher_lives_outside_the_plugin_package(tmp_path: Path) -> None:
    _install(tmp_path)

    launcher = tmp_path / "minimax" / "goalanchor" / "hook.py"
    plugin_launcher = tmp_path / "minimax" / "plugins" / "goalanchor" / "scripts" / "goalanchor-hook.py"

    assert launcher.is_file()
    assert plugin_launcher.is_file()


def test_install_preserves_unrelated_hooks_keys_and_other_events(tmp_path: Path) -> None:
    hooks_file = tmp_path / "minimax" / "hooks.json"
    hooks_file.parent.mkdir(parents=True)
    hooks_file.write_text(
        json.dumps(
            {
                "enabled": False,
                "someOtherKey": {"keep": True},
                "hooks": {
                    "SessionStart": [{"hooks": [{"type": "command", "command": "echo hi"}]}],
                    "PreToolUse": [{"matcher": "read", "hooks": [{"type": "command", "command": "x"}]}],
                },
            }
        ),
        encoding="utf-8",
    )

    _install(tmp_path)

    document = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert document["enabled"] is True
    assert document["someOtherKey"] == {"keep": True}
    assert document["hooks"]["SessionStart"][0]["hooks"][0]["command"] == "echo hi"
    matchers = [group.get("matcher") for group in document["hooks"]["PreToolUse"]]
    assert "read" in matchers
    assert len(document["hooks"]["PreToolUse"]) == 2


# --------------------------------------------------------------------------
# the plugin package
# --------------------------------------------------------------------------


def test_the_plugin_manifest_matches_the_minimax_v1_contract() -> None:
    manifest = plugin.render_manifest(version="0.10.3")

    assert manifest["schemaVersion"] == 1
    assert manifest["name"] == "goalanchor"
    assert manifest["version"] == "0.10.3"
    assert manifest["author"] == "GoalAnchor"
    assert manifest["icon"] == "icon.png"
    assert manifest["darkIcon"] == "icon-dark.png"
    assert manifest["category"] == "Code"
    assert manifest["mcpServers"] == ["servers.mcp.json"]
    assert manifest["skills"] == ["skills/goalanchor/SKILL.md"]
    assert manifest["hooks"] == ["hooks/hooks.json"]
    assert manifest["apps"] == []
    assert manifest["exampleQueries"]
    # The manifest only uses package relative paths with "/" separators.
    for key in ("mcpServers", "skills", "hooks"):
        for entry in manifest[key]:
            assert "\\" not in entry
            assert not entry.startswith("/")


def test_the_plugin_package_has_the_expected_layout(tmp_path: Path) -> None:
    _install(tmp_path)

    package = tmp_path / "minimax" / "plugins" / "goalanchor"
    assert (package / ".minimax-plugin" / "plugin.json").is_file()
    assert (package / "servers.mcp.json").is_file()
    assert (package / "hooks" / "hooks.json").is_file()
    assert (package / "scripts" / "goalanchor-hook.py").is_file()
    assert (package / "skills" / "goalanchor" / "SKILL.md").is_file()
    assert (package / "icon.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert (package / "icon-dark.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    # The launcher is GoalAnchor owned and points at the gate.
    launcher = (package / "scripts" / "goalanchor-hook.py").read_text(encoding="utf-8")
    assert "goalanchor._minimax_code.hook" in launcher
    assert "host" not in launcher


def test_the_package_hooks_file_declares_a_different_event_than_the_gate(tmp_path: Path) -> None:
    _install(tmp_path)

    package = tmp_path / "minimax" / "plugins" / "goalanchor"
    package_hooks = json.loads((package / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    user_hooks = json.loads((tmp_path / "minimax" / "hooks.json").read_text(encoding="utf-8"))

    # One PreToolUse gate only: the runtime runs the user-scope and the
    # plugin-scope handlers of an event together and merges their decisions.
    assert "PreToolUse" not in package_hooks["hooks"]
    assert "SessionStart" in package_hooks["hooks"]
    assert "PreToolUse" in user_hooks["hooks"]


def test_the_skill_is_installed_into_the_agent_skill_root_and_the_package(tmp_path: Path) -> None:
    _install(tmp_path)

    agent_skill = tmp_path / "minimax" / "agents" / "mavis" / "skills" / "goalanchor"
    assert (agent_skill / "SKILL.md").is_file()
    assert (agent_skill / "references" / "agent-runtime.md").is_file()
    package_skill = tmp_path / "minimax" / "plugins" / "goalanchor" / "skills" / "goalanchor"
    assert (package_skill / "SKILL.md").is_file()


# --------------------------------------------------------------------------
# installer behaviour
# --------------------------------------------------------------------------


def test_the_report_lists_the_stores_the_gate_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate reads every store among its anchors, not one fixed path.

    The report has to name the same files the gate reads, otherwise a user
    cannot tell which store a grant has to be issued into.
    """

    data_dir = tmp_path / "minimax"
    # The gate resolves the project store from its working directory, so the
    # test runs in a temporary one.
    monkeypatch.chdir(tmp_path)

    install.install(scope="user", data_dir=data_dir, skill_source=SOURCE)

    store = paths.grants_path(tmp_path)
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])

    report = install.verify(scope="user", data_dir=data_dir)
    assert str(store) in report["grant_stores_read"]
    # Only stores that exist are listed: a store that does not exist cannot
    # hold a grant, and the gate never creates one.
    assert all(Path(path).is_file() for path in report["grant_stores_read"])


def test_verify_reports_the_installed_enforcement_mode(tmp_path: Path) -> None:
    """The host never reports the mode, so verify has to read it back.

    A user who switched the gate from audit to enforce needs to see that the
    switch took effect instead of trusting the installer.
    """

    data_dir = tmp_path / "minimax"

    install.install(scope="user", data_dir=data_dir, skill_source=SOURCE)
    report = install.verify(scope="user", data_dir=data_dir)
    assert report["enforcement"] == "audit"

    install.install(scope="user", data_dir=data_dir, skill_source=SOURCE, enforcement="enforce")
    report = install.verify(scope="user", data_dir=data_dir)
    assert report["enforcement"] == "enforce"


def test_install_is_idempotent(tmp_path: Path) -> None:
    first = _install(tmp_path)
    second = _install(tmp_path)

    document = json.loads((tmp_path / "minimax" / "hooks.json").read_text(encoding="utf-8"))
    assert len(document["hooks"]["PreToolUse"]) == 1
    assert first["written"] == second["written"]
    assert not list((tmp_path / "minimax" / "plugins").glob(".goalanchor.staging"))


def test_install_dry_run_writes_nothing(tmp_path: Path) -> None:
    _install(tmp_path, dry_run=True)

    assert not (tmp_path / "minimax" / "hooks.json").exists()
    assert not (tmp_path / "minimax" / "plugins" / "goalanchor").exists()


def test_install_refuses_to_write_through_a_symlinked_plugin_directory(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "marker.txt").write_text("keep me", encoding="utf-8")
    plugins = tmp_path / "minimax" / "plugins"
    plugins.mkdir(parents=True)
    link = plugins / "goalanchor"
    try:
        link.symlink_to(shared, target_is_directory=True)
    except OSError:
        pytest.skip("this environment cannot create directory symlinks")

    with pytest.raises(ValueError, match="symlink"):
        _install(tmp_path)

    assert link.is_symlink()
    assert (shared / "marker.txt").is_file()


def test_install_merges_the_mcp_server_and_preserves_the_other_servers(tmp_path: Path) -> None:
    mcp_file = tmp_path / "minimax" / "mcp.json"
    mcp_file.parent.mkdir(parents=True)
    mcp_file.write_text(
        json.dumps({"mcpServers": {"node_repl": {"type": "stdio", "command": "node_repl.exe"}}}),
        encoding="utf-8",
    )

    _install(tmp_path, with_user_mcp=True)

    document = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert "node_repl" in document["mcpServers"]
    assert "goalanchor" in document["mcpServers"]
    assert document["mcpServers"]["goalanchor"]["args"] == ["-m", "goalanchor.mcp_server"]


def test_verify_reports_the_installed_parts(tmp_path: Path) -> None:
    _install(tmp_path)

    report = install.verify(scope="user", data_dir=tmp_path / "minimax")

    assert report["plugin_installed"] is True
    assert report["plugin_manifest_present"] is True
    assert report["plugin_icons_present"] is True
    assert report["hooks_enabled"] is True
    assert report["gate_registered"] is True
    assert report["skill_installed"] is True
    assert report["ok"] is True


def test_uninstall_removes_only_what_goalanchor_owns(tmp_path: Path) -> None:
    _install(tmp_path, with_user_mcp=True)
    foreign = tmp_path / "minimax" / "agents" / "mavis" / "skills" / "other"
    foreign.mkdir(parents=True)
    (foreign / "SKILL.md").write_text("keep me", encoding="utf-8")

    result = install.uninstall(scope="user", data_dir=tmp_path / "minimax")

    assert result["removed"]
    assert not (tmp_path / "minimax" / "plugins" / "goalanchor").exists()
    assert not (tmp_path / "minimax" / "agents" / "mavis" / "skills" / "goalanchor").exists()
    assert foreign.is_dir()
    assert (foreign / "SKILL.md").is_file()
    document = json.loads((tmp_path / "minimax" / "hooks.json").read_text(encoding="utf-8"))
    assert "PreToolUse" not in document.get("hooks", {})


# --------------------------------------------------------------------------
# data root resolution and the CLI
# --------------------------------------------------------------------------


def test_the_data_root_follows_the_minimax_layout() -> None:
    assert paths.data_dir("C:/Users/tester") == Path("C:/Users/tester/.minimax")
    assert paths.data_dir("C:/Users/tester", environ={"MINIMAX_DATA_DIR": "D:/mm"}) == Path("D:/mm")
    assert paths.data_dir("C:/Users/tester", environ={"MAVIS_DATA_DIR": "D:/mm2"}) == Path("D:/mm2")
    assert paths.data_dir("C:/Users/tester", profile="work") == Path("C:/Users/tester/.minimax-work")
    assert paths.data_dir(override="E:/explicit") == Path("E:/explicit")


def test_the_cli_returns_an_exit_code_and_a_json_result(tmp_path: Path) -> None:
    code, result = cli.run(
        [
            "install",
            "--data-dir",
            str(tmp_path / "minimax"),
            "--home",
            str(tmp_path / "home"),
            "--source",
            str(SOURCE),
            "--python",
            sys.executable,
        ]
    )

    assert code == cli.EXIT_OK
    assert result["host"] == "minimax-code"
    json.dumps(result)  # the result has to stay JSON-able

    verify_code, verify_result = cli.run(
        ["verify", "--data-dir", str(tmp_path / "minimax"), "--home", str(tmp_path / "home")]
    )
    assert verify_code == cli.EXIT_OK
    assert verify_result["ok"] is True


def test_the_cli_reports_a_failure_as_an_exit_code(tmp_path: Path) -> None:
    code, result = cli.run(
        ["install", "--data-dir", str(tmp_path / "minimax"), "--source", str(tmp_path / "missing")]
    )

    assert code == cli.EXIT_ERROR
    assert "error" in result


def test_the_skill_bundle_is_in_sync() -> None:
    bundled = ROOT / "goalanchor" / "_skill"
    for relative in ("SKILL.md", "agents/openai.yaml", "references/agent-runtime.md"):
        assert (bundled / relative).read_bytes() == (SOURCE / relative).read_bytes()
    assert shutil.which is not None


_RESERVED_BASENAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{index}" for prefix in ("COM", "LPT") for index in range(1, 10)
}


def test_the_plugin_package_obeys_the_minimax_v1_limits(tmp_path: Path) -> None:
    _install(tmp_path)

    package = tmp_path / "minimax" / "plugins" / "goalanchor"
    entries = 0
    files = 0
    total = 0
    seen: set[str] = set()
    for path in sorted(package.rglob("*")):
        entries += 1
        assert not path.is_symlink()
        relative = path.relative_to(package).as_posix()
        assert len(relative.encode("ascii")) <= 512
        assert len(relative.split("/")) <= 16
        for segment in relative.split("/"):
            assert re.fullmatch(r"[A-Za-z0-9._-]+", segment), segment
            assert segment not in {".", ".."}
            assert not segment.endswith(".")
            assert len(segment.encode("ascii")) <= 128
            assert segment.split(".")[0].upper() not in _RESERVED_BASENAMES
        assert relative.lower() not in seen
        seen.add(relative.lower())
        if path.is_file():
            files += 1
            size = path.stat().st_size
            total += size
            assert size <= 16 * 1024 * 1024
    assert entries <= 2048
    assert files <= 1024
    assert total <= 64 * 1024 * 1024


def test_the_package_mcp_file_uses_the_documented_stdio_shape(tmp_path: Path) -> None:
    _install(tmp_path)

    package = tmp_path / "minimax" / "plugins" / "goalanchor"
    document = json.loads((package / "servers.mcp.json").read_text(encoding="utf-8"))

    assert document["schemaVersion"] == 1
    server = document["mcpServers"]["goalanchor"]
    assert server["type"] == "stdio"
    assert server["args"] == ["-m", "goalanchor.mcp_server"]
    assert server["command"]
    assert isinstance(server["env"], dict)


def test_the_package_mcp_command_is_a_path_resolved_interpreter(tmp_path: Path) -> None:
    # A MiniMax plugin package may only launch a PATH-resolved executable: the
    # runtime reads every *.mcp.json of a package in its "official" mode and
    # rejects a command that contains a path separator
    # ("MCP_SCHEMA_INVALID: <name> must launch package files through a PATH
    # interpreter", @mavis/local-runtime-v2 .../plugin-system/mcp/config.js).
    _install(tmp_path)

    package = tmp_path / "minimax" / "plugins" / "goalanchor"
    document = json.loads((package / "servers.mcp.json").read_text(encoding="utf-8"))
    command = document["mcpServers"]["goalanchor"]["command"]

    assert "/" not in command
    assert "\\" not in command
    assert command == plugin.path_interpreter(sys.executable)
    # The source root travels in the environment, so the server finds the package.
    assert document["mcpServers"]["goalanchor"]["env"]["PYTHONPATH"]


def test_the_hook_command_may_use_the_absolute_interpreter(tmp_path: Path) -> None:
    # A hook command is not restricted the way a package MCP command is.
    _install(tmp_path)

    document = json.loads((tmp_path / "minimax" / "hooks.json").read_text(encoding="utf-8"))
    command = document["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

    assert sys.executable in command


def test_the_default_install_leaves_the_host_mcp_file_alone(tmp_path: Path) -> None:
    mcp_file = tmp_path / "minimax" / "mcp.json"
    mcp_file.parent.mkdir(parents=True)
    mcp_file.write_text(
        json.dumps({"mcpServers": {"node_repl": {"type": "stdio", "command": "node_repl.exe"}}}),
        encoding="utf-8",
    )

    report = _install(tmp_path)

    # The plugin package already declares the MCP server; registering it in the
    # host file as well would expose the same tools twice.
    assert report["skipped"] == ["user scope MCP server"]
    document = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert list(document["mcpServers"]) == ["node_repl"]


def test_the_package_mcp_file_is_the_one_the_manifest_declares(tmp_path: Path) -> None:
    _install(tmp_path)

    package = tmp_path / "minimax" / "plugins" / "goalanchor"
    manifest = json.loads(
        (package / ".minimax-plugin" / "plugin.json").read_text(encoding="utf-8")
    )

    assert manifest["mcpServers"] == ["servers.mcp.json"]
    assert (package / manifest["mcpServers"][0]).is_file()
    assert manifest["skills"] == ["skills/goalanchor/SKILL.md"]
    assert (package / manifest["skills"][0]).is_file()
    assert manifest["hooks"] == ["hooks/hooks.json"]
    assert (package / manifest["hooks"][0]).is_file()
    assert (package / manifest["icon"]).is_file()
    assert (package / manifest["darkIcon"]).is_file()
