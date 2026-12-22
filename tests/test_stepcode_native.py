from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from goalanchor._grants import issue
from goalanchor._stepcode import guard_cli, paths
from goalanchor._stepcode.agents import ROLES, render_profile, render_profiles
from goalanchor._stepcode.guard import classify, render_extension, requires_grant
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


def test_extension_source_carries_the_store_and_the_guard_module() -> None:
    source = render_extension(python="C:/python.exe", store_path="C:/store/grants.sqlite3")

    assert 'export default (pi) =>' in source
    assert 'pi.on("tool_call"' in source
    assert "C:/store/grants.sqlite3" in source
    assert guard_cli.__name__.rsplit(".", 1)[-1] == "guard_cli"
    assert "goalanchor._stepcode.guard_cli" in source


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
