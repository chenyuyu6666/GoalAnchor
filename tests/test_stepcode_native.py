from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from goalanchor._grants import issue
from goalanchor._stepcode import guard_cli, paths
from goalanchor._stepcode.agents import ROLES, render_profile, render_profiles
from goalanchor._stepcode.guard import (
    classify,
    is_exempt,
    render_extension,
    requires_grant,
)
from goalanchor._stepcode.install import install, uninstall, verify
from goalanchor._stepcode.plugin import PLUGIN_FILE, render_manifest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "goalanchor"


def test_read_only_tools_are_recognised_and_others_fail_closed() -> None:
    assert classify("read") == "read-only"
    assert classify("ls") == "read-only"
    assert classify("grep") == "read-only"
    assert classify("find") == "read-only"
    assert classify("bash") == "mutating"
    assert classify("edit") == "mutating"
    assert classify("write") == "mutating"
    # An unknown tool may change the workspace, so it is gated.
    assert classify("some_future_tool") == "unknown"
    assert requires_grant("read") is False
    assert requires_grant("some_future_tool") is True


def test_extension_source_carries_the_guard_module_and_the_exemption() -> None:
    source = render_extension(python="C:/python.exe", enforcement="enforce")

    assert 'export default (pi) =>' in source
    assert 'pi.on("tool_call"' in source
    assert guard_cli.__name__.rsplit(".", 1)[-1] == "guard_cli"
    assert "goalanchor._stepcode.guard_cli" in source
    assert "--enforcement" in source
    assert f"const ENFORCEMENT = {json.dumps('enforce')}" in source
    # The store is resolved at runtime, so one installation serves every
    # project instead of freezing the install-time one.
    assert "const STORE = null;" in source


def test_the_rendered_extension_is_valid_javascript_without_a_pinned_store(
    tmp_path: Path,
) -> None:
    """The template renders JSON literals.

    A Python ``repr`` would emit ``None`` for the unpinned store, which is
    not a JavaScript literal, so the whole extension would fail to parse and
    every tool call would break.
    """

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node required for the StepCode extension tests")
    extension = tmp_path / "goalanchor-guard.mjs"
    extension.write_text(
        render_extension(python=sys.executable, store_path=None, enforcement="audit"),
        encoding="utf-8",
    )

    source = extension.read_text(encoding="utf-8")
    assert "const STORE = null;" in source
    assert "None" not in source

    completed = subprocess.run(
        [node, "--check", str(extension)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=120,
        encoding="utf-8",
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_the_grant_issuer_is_never_gated() -> None:
    """The tool that issues the grants has to reach the MCP server.

    Gating it would block the very call that authorises the next operation,
    so no operation could ever be authorised.
    """

    assert is_exempt("goalanchor__goalanchor_preflight") is True
    assert is_exempt("goalanchor_preflight") is True
    assert requires_grant("goalanchor__goalanchor_preflight") is False
    assert requires_grant("goalanchor_preflight") is False
    assert "goalanchor_" in render_extension(python="C:/python.exe")


def test_guard_cli_allows_a_granted_operation_and_denies_others(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])

    allowed = guard_cli.main(
        [
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls"}),
        ]
    )
    denied = guard_cli.main(
        [
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "rm -rf /"}),
        ]
    )

    assert allowed == guard_cli.EXIT_ALLOWED
    assert denied == guard_cli.EXIT_DENIED


def test_guard_cli_consumes_a_grant_only_once(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "write", "input": {"path": "a.txt"}}])
    arguments = [
        "consume",
        "--store",
        str(store),
        "--session",
        "session-1",
        "--model",
        "model-1",
        "--tool",
        "write",
        "--input-json",
        json.dumps({"path": "a.txt"}),
    ]

    assert guard_cli.main(arguments) == guard_cli.EXIT_ALLOWED
    assert guard_cli.main(arguments) == guard_cli.EXIT_DENIED


def test_guard_cli_fails_closed_when_the_store_cannot_be_read(tmp_path: Path) -> None:
    broken = tmp_path / "not-a-database"
    broken.write_text("this is not a sqlite file", encoding="utf-8")

    code = guard_cli.main(
        [
            "consume",
            "--store",
            str(broken),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            "{}",
        ]
    )

    assert code != guard_cli.EXIT_ALLOWED


def test_a_grant_is_found_whatever_spelling_of_the_tool_the_record_used(
    tmp_path: Path,
) -> None:
    """The record names the tool, the host names the tool it runs.

    A record written for another host may spell the name differently -
    ``Bash`` against ``bash``.  Both name the same operation, so the grant
    has to be found: a grant that cannot be found is a grant that can never
    be used, and the operation would be denied for good.
    """

    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "Bash", "input": {"command": "ls"}}])

    allowed = guard_cli.main(
        [
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls"}),
        ]
    )

    assert allowed == guard_cli.EXIT_ALLOWED


def test_a_grant_is_found_although_the_host_spelled_a_number_differently(
    tmp_path: Path,
) -> None:
    """One number has two spellings, and the host only keeps one of them.

    The grant issuer hashes the input as Python parsed it from the record,
    so a record that wrote ``30.0`` hashes differently from the ``30`` the
    host reports.  The two name the same operation.
    """

    store = tmp_path / "grants.sqlite3"
    issue(
        store,
        "session-1",
        "model-1",
        [{"tool": "bash", "input": {"command": "ls", "timeout": 30.0}}],
    )

    allowed = guard_cli.main(
        [
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls", "timeout": 30}),
        ]
    )
    denied = guard_cli.main(
        [
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls", "timeout": 31}),
        ]
    )

    assert allowed == guard_cli.EXIT_ALLOWED
    assert denied == guard_cli.EXIT_DENIED


def test_a_broken_store_does_not_hide_a_good_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate reads several stores because it cannot see which one the
    MCP server wrote to.  One unreadable file must not end the search."""

    from goalanchor import _grants

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    project = tmp_path / "project"
    store_dir = project / ".goalanchor" / "stepcode"
    store_dir.mkdir(parents=True)
    (store_dir / "grants.sqlite3").write_text("this is not a sqlite file", encoding="utf-8")
    store = _grants.host_store_path("stepcode", project_root=home)
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])
    monkeypatch.chdir(project)

    code = guard_cli.main(
        [
            "consume",
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls"}),
        ]
    )

    assert code == guard_cli.EXIT_ALLOWED


def test_audit_mode_survives_a_broken_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit mode observes; it never blocks, not even on a broken store."""

    from goalanchor import _grants

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    project = tmp_path / "project"
    store_dir = project / ".goalanchor" / "stepcode"
    store_dir.mkdir(parents=True)
    (store_dir / "grants.sqlite3").write_text("this is not a sqlite file", encoding="utf-8")
    store = _grants.host_store_path("stepcode", project_root=home)
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])
    monkeypatch.chdir(project)

    code = guard_cli.main(
        [
            "consume",
            "--enforcement",
            "audit",
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls"}),
        ]
    )

    assert code == guard_cli.EXIT_ALLOWED


def test_the_gate_reads_a_large_payload_over_stdin(tmp_path: Path) -> None:
    """A command line holds 32767 characters on Windows.

    One legal operation may be 32 KiB, so the payload cannot travel on the
    command line: the helper has to read it from stdin.
    """

    store = tmp_path / "grants.sqlite3"
    payload = {"command": "echo " + "a" * 40000}
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": payload}])

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "goalanchor._stepcode.guard_cli",
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-stdin",
        ],
        cwd=ROOT,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_the_extension_does_not_put_the_payload_on_the_command_line() -> None:
    """A payload on the command line breaks on the operations preflight accepts."""

    source = render_extension(python="C:/python.exe", enforcement="enforce")

    assert "--input-stdin" in source
    assert "--input-json" not in source


def test_guard_cli_runs_as_a_module(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "goalanchor._stepcode.guard_cli",
            "consume",
            "--store",
            str(store),
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls"}),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr


def test_audit_mode_records_the_decision_without_consuming_the_grant(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])
    arguments = [
        "consume",
        "--store",
        str(store),
        "--enforcement",
        "audit",
        "--session",
        "session-1",
        "--model",
        "model-1",
        "--tool",
        "bash",
        "--input-json",
        json.dumps({"command": "ls"}),
    ]

    assert guard_cli.main(arguments) == guard_cli.EXIT_ALLOWED

    records = [
        json.loads(line)
        for line in (tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert records[-1]["enforcement"] == "audit"
    assert records[-1]["decision"] == "allow"
    # The grant is still there: audit mode observes, it does not consume.
    enforce = list(arguments)
    enforce[enforce.index("audit")] = "enforce"
    assert guard_cli.main(enforce) == guard_cli.EXIT_ALLOWED


def test_enforcement_off_never_touches_the_store(tmp_path: Path) -> None:
    store = tmp_path / "grants.sqlite3"

    code = guard_cli.main(
        [
            "consume",
            "--store",
            str(store),
            "--enforcement",
            "off",
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            "{}",
        ]
    )

    assert code == guard_cli.EXIT_ALLOWED
    assert not store.exists()
    assert not (tmp_path / "audit.jsonl").exists()


def test_the_store_is_resolved_from_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A user scope installation has to serve every project."""

    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    monkeypatch.chdir(project)

    assert guard_cli.resolve_store() == project / ".goalanchor" / "stepcode" / "grants.sqlite3"


def test_the_guard_finds_a_grant_the_mcp_server_wrote_in_the_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host may start the MCP server in the home directory.

    The grant is written there, so the gate has to look there as well.
    """

    from goalanchor import _grants

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    store = _grants.host_store_path("stepcode", project_root=home)
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])
    # The guard runs somewhere else, so only the home store holds the grant.
    monkeypatch.chdir(tmp_path)

    code = guard_cli.main(
        [
            "consume",
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            json.dumps({"command": "ls"}),
        ]
    )

    assert code == guard_cli.EXIT_ALLOWED


def test_audit_mode_allows_a_tool_call_when_no_store_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit mode observes; it never blocks.

    Without a store nothing was ever issued for this host, so the gate has
    nothing to report either - but the tool call still has to go through.
    """

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(tmp_path)

    code = guard_cli.main(
        [
            "consume",
            "--enforcement",
            "audit",
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            "{}",
        ]
    )

    assert code == guard_cli.EXIT_ALLOWED
    # The gate resolves the store from its own working directory.
    store = guard_cli.resolve_store()
    assert not store.exists()
    record = json.loads(guard_cli.audit_path(store).read_text(encoding="utf-8").splitlines()[-1])
    assert record["decision"] == "allow"
    assert record["enforcement"] == "audit"
    assert "no one-time grant covers" in record["reason"]


def test_the_guard_does_not_create_a_grant_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The store belongs to the MCP server that issues the grants."""

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(tmp_path)

    code = guard_cli.main(
        [
            "consume",
            "--session",
            "session-1",
            "--model",
            "model-1",
            "--tool",
            "bash",
            "--input-json",
            "{}",
        ]
    )

    assert code == guard_cli.EXIT_DENIED
    # The audit trail is written, but no grant store is created.
    from goalanchor import _grants

    assert not _grants.host_store_path("stepcode", project_root=tmp_path).exists()
    assert not _grants.host_store_path("stepcode", project_root=home).exists()


def test_the_extension_behaviour_suite(tmp_path: Path) -> None:
    """The extension is JavaScript generated from a Python template.

    The python side carries its own copy of the classification rules, so the
    rendered extension is the only place where the two can drift apart: the
    node suite drives the real extension, including the exemption that keeps
    the grant issuer reachable.
    """

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node required for the StepCode extension tests")
    store = tmp_path / "grants.sqlite3"
    issue(
        store,
        "session-1",
        "model-1",
        [
            {"tool": "bash", "input": {"command": "ls"}},
            # The record may name the tool the way another host spells it.
            {"tool": "Bash", "input": {"command": "echo casing"}},
            # The record may spell a number as a float.
            {"tool": "bash", "input": {"command": "echo float", "timeout": 30.0}},
        ],
    )
    extension = tmp_path / "goalanchor-guard.mjs"
    extension.write_text(
        render_extension(python=sys.executable, store_path=str(store), enforcement="enforce"),
        encoding="utf-8",
    )

    completed = subprocess.run(
        [node, "--test", "tests/js/test_stepcode_extension.cjs"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=120,
        encoding="utf-8",
        env={**os.environ, "GOALANCHOR_TEST_EXTENSION": str(extension)},
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_the_report_lists_the_stores_the_gate_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard reads every store among its anchors, not one fixed path.

    The report has to name the same files the guard reads, otherwise a user
    cannot tell which store a grant has to be issued into.
    """

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    # The guard resolves the store from its working directory.
    monkeypatch.chdir(tmp_path)

    install(scope="user", home=home, skill_source=SOURCE)

    store = paths.grants_path()
    issue(store, "session-1", "model-1", [{"tool": "bash", "input": {"command": "ls"}}])

    report = install(scope="user", home=home, skill_source=SOURCE)
    assert str(store) in report["grant_stores_read"]
    # Only stores that exist are listed: a store that does not exist cannot
    # hold a grant, and the guard never creates one.
    assert all(Path(path).is_file() for path in report["grant_stores_read"])


def test_review_profiles_carry_the_role_contract() -> None:
    profiles = render_profiles()

    assert set(profiles) == {spec["file"] for spec in ROLES.values()}
    for body in profiles.values():
        assert body.startswith("---\n")
        assert "name: goalanchor-" in body
        assert "description:" in body
        assert '"verdict"' in body
    arbiter = render_profile("arbiter")
    # The arbiter contract has no findings field; the reviewer contract has.
    assert '"findings"' not in arbiter
    assert '"findings"' in render_profile("reviewer")
    # The field rule follows the schema: only the roles whose result carries
    # findings are told to fill them in.
    assert "findings must be a non-empty array" not in arbiter
    assert "findings must be a non-empty array" in render_profile("reviewer")
    assert "findings must be a non-empty array" in render_profile("meta_reviewer")


def test_plugin_manifest_declares_the_skill_directory() -> None:
    manifest = render_manifest(version="0.10.3", description="GoalAnchor")

    assert manifest["id"] == "goalanchor"
    assert manifest["version"] == "0.10.3"
    assert manifest["skills"] == ["skills"]
    # The MCP server stays in the host configuration; a plugin server would be
    # namespaced and would duplicate it.
    assert "mcpServers" not in manifest


def test_the_mcp_entry_names_the_host(tmp_path: Path) -> None:
    """The MCP server issues the grants, and it has to know the host.

    Every host keeps its own grant store.  A server that does not know its
    host issues the grants into another host's store, and the gate of this
    host never reads them: every operation would be denied although it was
    approved.
    """

    home = tmp_path / "home"

    install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)

    config = paths.config_root(home) / "config.toml"
    document = tomllib.loads(config.read_text(encoding="utf-8"))
    entry = document["mcp_servers"]["goalanchor"]
    assert entry["env"]["GOALANCHOR_HOST"] == "stepcode"
    """

    home = tmp_path / "home"

<<<<<<< HEAD
    install(scope="user", home=home, skill_source=SOURCE)

    config = (home / ".stepcode" / "config.toml").read_text(encoding="utf-8")
    assert 'GOALANCHOR_HOST = "stepcode"' in config
=======
    install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)

    config = paths.config_root(home) / "config.toml"
    document = tomllib.loads(config.read_text(encoding="utf-8"))
    entry = document["mcp_servers"]["goalanchor"]
    assert entry["env"]["GOALANCHOR_HOST"] == "stepcode"
>>>>>>> a51d332 (fix(stepcode): 修掉 StepCode 门控的五处缺陷)


def test_install_writes_the_native_assets_and_is_idempotent(tmp_path: Path) -> None:
    home = tmp_path / "home"

    first = install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)
    second = install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)

    extension = paths.extension_path(home)
    assert extension.is_file()
    assert "goalanchor._stepcode.guard_cli" in extension.read_text(encoding="utf-8")
    for name in (spec["file"] for spec in ROLES.values()):
        assert (paths.agents_dir(home) / name).is_file()
    manifest = paths.plugin_dir(home) / PLUGIN_FILE
    assert manifest.is_file()
    assert json.loads(manifest.read_text(encoding="utf-8"))["id"] == "goalanchor"
    assert (paths.plugin_dir(home) / "skills" / "goalanchor" / "SKILL.md").is_file()
    config = (paths.config_root(home) / "config.toml").read_text(encoding="utf-8")
    assert "mcp_servers.goalanchor" in config
    assert first["written"] == second["written"]


def test_install_dry_run_writes_nothing(tmp_path: Path) -> None:
    home = tmp_path / "home"

    install(scope="user", home=home, skill_source=SOURCE, dry_run=True)

    assert not paths.config_root(home).exists()


def test_install_writes_the_enforcement_mode_and_can_switch_it(tmp_path: Path) -> None:
    """The documented rollout starts in audit mode and switches to enforce."""

    home = tmp_path / "home"
    extension = paths.extension_path(home)

    install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)
    assert f"const ENFORCEMENT = {json.dumps('audit')}" in extension.read_text(encoding="utf-8")
    assert verify(scope="user", home=home)["enforcement"] == "audit"

    install(
        scope="user",
        home=home,
        skill_source=SOURCE,
        python=sys.executable,
        enforcement="enforce",
    )
    assert f"const ENFORCEMENT = {json.dumps('enforce')}" in extension.read_text(encoding="utf-8")
    assert verify(scope="user", home=home)["enforcement"] == "enforce"


def test_install_does_not_pin_the_install_time_project(tmp_path: Path) -> None:
    """One user scope installation has to serve every project."""

    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text("[project]\n", encoding="utf-8")

    install(scope="user", home=home, project_root=project, skill_source=SOURCE)

    source = paths.extension_path(home).read_text(encoding="utf-8")
    assert "const STORE = null;" in source
    assert str(project / ".goalanchor") not in source


def test_verify_reports_the_installed_parts(tmp_path: Path) -> None:
    home = tmp_path / "home"
    install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)

    report = verify(scope="user", home=home)

    assert report["extension_installed"] is True
    assert report["plugin_installed"] is True
    assert report["mcp_registered"] is True
    assert len(report["agent_profiles"]) == len(ROLES)


def test_uninstall_removes_only_what_goalanchor_owns(tmp_path: Path) -> None:
    home = tmp_path / "home"
    install(scope="user", home=home, skill_source=SOURCE, python=sys.executable)
    foreign = paths.agents_dir(home) / "someone-else.md"
    foreign.write_text("keep me", encoding="utf-8")

    result = uninstall(scope="user", home=home)

    assert result["removed"]
    assert not paths.extension_path(home).exists()
    assert foreign.is_file()
