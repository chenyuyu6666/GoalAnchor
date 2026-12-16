from __future__ import annotations

from pathlib import Path

import pytest

from goalanchor._antigravity import install as antigravity_install
from goalanchor._antigravity.mcp_config import (
    load_json,
    merge_servers,
    remove_servers,
    write_json,
)


def test_merge_servers_preserves_unrelated_entries() -> None:
    current = {"mcpServers": {"other": {"command": "other"}}, "theme": "dark"}
    merged = merge_servers(current, {"goalanchor": {"command": "python", "args": ["-m", "x"]}})
    assert merged["theme"] == "dark"
    assert merged["mcpServers"]["other"] == {"command": "other"}
    assert merged["mcpServers"]["goalanchor"]["command"] == "python"
    updated, removed = remove_servers(merged, {"goalanchor"})
    assert removed == ["goalanchor"]
    assert "goalanchor" not in updated["mcpServers"]
    assert "other" in updated["mcpServers"]


def test_write_json_is_atomic_and_keeps_backup(tmp_path: Path) -> None:
    path = tmp_path / "mcp_config.json"
    write_json(path, {"mcpServers": {"a": {"command": "a"}}})
    write_json(path, {"mcpServers": {"a": {"command": "b"}}})
    assert load_json(path)["mcpServers"]["a"]["command"] == "b"
    assert load_json(path.with_name("mcp_config.json.bak"))["mcpServers"]["a"]["command"] == "a"
    assert not path.with_name("mcp_config.json.tmp").exists()


def test_dry_run_does_not_create_plugin(tmp_path: Path) -> None:
    result = antigravity_install.install(
        scope="project",
        project=tmp_path,
        with_graphify=False,
        hooks="audit",
        dry_run=True,
    )
    assert result["dry_run"] is True
    assert result["servers"] == ["goalanchor"]
    assert not (tmp_path / ".agents" / "plugins" / "goalanchor-antigravity").exists()


def test_plugin_assets_and_generated_config_are_consistent(tmp_path: Path) -> None:
    plugin = tmp_path / "plugin"
    antigravity_install._copy_assets(plugin)
    manifest = load_json(plugin / "plugin.json")
    assert manifest["name"] == "goalanchor"
    assert manifest["version"]
    servers = antigravity_install._mcp_servers(tmp_path, with_graphify=True)
    assert sorted(servers) == ["goalanchor", "graphify"]
    assert servers["goalanchor"]["args"] == ["-m", "goalanchor.mcp_server"]
    assert "graphify.serve" in servers["graphify"]["args"]
    hooks = antigravity_install._hooks_config(with_graphify=True, hooks="audit")
    assert "goalanchor-gate" in hooks
    assert "graphify-session" in hooks
    assert "graphify-reminder" in hooks
    assert hooks["goalanchor-gate"]["PreToolUse"][0]["matcher"].startswith("run_command")


def test_owned_server_detection_does_not_claim_foreign_servers() -> None:
    assert antigravity_install._looks_like_ours(
        "goalanchor", {"command": "python", "args": ["-m", "goalanchor.mcp_server"]}
    )
    assert antigravity_install._looks_like_ours(
        "graphify", {"command": "uv", "args": ["run", "-m", "graphify.serve"]}
    )
    assert not antigravity_install._looks_like_ours(
        "goalanchor", {"command": "other", "args": ["serve"]}
    )


def test_workspace_root_dry_run_plan_does_not_create_files(tmp_path: Path) -> None:
    code = tmp_path / "code"
    workspace = tmp_path / "workspace"
    result = antigravity_install.install(
        scope="project",
        project=code,
        workspace_root=workspace,
        with_graphify=False,
        hooks="audit",
        dry_run=True,
    )
    assert result["workspace_root"] == str(workspace.resolve())
    assert result["workspace_plugin_dir"] == str(
        workspace.resolve() / ".agents" / "plugins" / "goalanchor"
    )
    assert result["workspace_mcp_config"] == str(
        workspace.resolve() / ".agents" / "plugins" / "goalanchor" / "mcp_config.json"
    )
    assert not workspace.exists()


def test_mirror_plugin_copies_and_refuses_foreign_directory(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "workspace" / ".agents" / "plugins" / "goalanchor"
    antigravity_install._copy_assets(source)
    report = antigravity_install._mirror_plugin(source, target)
    assert report["status"] == "copied"
    assert load_json(target / "plugin.json")["name"] == "goalanchor"
    assert antigravity_install._mirror_plugin(source, target)["status"] == "updated"
    manifest = load_json(target / "plugin.json")
    manifest["name"] = "foreign"
    write_json(target / "plugin.json", manifest, backup=False)
    with pytest.raises(ValueError, match="not owned by GoalAnchor"):
        antigravity_install._mirror_plugin(source, target)


def test_uninstall_refuses_foreign_workspace_plugin(tmp_path: Path) -> None:
    code = tmp_path / "code"
    workspace = tmp_path / "workspace"
    target = workspace / ".agents" / "plugins" / "goalanchor"
    antigravity_install._copy_assets(target)
    manifest = load_json(target / "plugin.json")
    manifest["name"] = "foreign"
    write_json(target / "plugin.json", manifest, backup=False)
    with pytest.raises(ValueError, match="not owned by GoalAnchor"):
        antigravity_install.uninstall(scope="project", project=code, workspace_root=workspace)


def test_uninstall_removes_code_and_workspace_plugins(tmp_path: Path) -> None:
    code = tmp_path / "code"
    workspace = tmp_path / "workspace"
    code_plugin = code / ".agents" / "plugins" / "goalanchor"
    workspace_plugin = workspace / ".agents" / "plugins" / "goalanchor"
    antigravity_install._copy_assets(code_plugin)
    antigravity_install._copy_assets(workspace_plugin)
    result = antigravity_install.uninstall(
        scope="project",
        project=code,
        workspace_root=workspace,
    )
    assert result["removed"] is True
    assert result["workspace_removed"] is True
    assert not code_plugin.exists()
    assert not workspace_plugin.exists()


def test_graphify_out_override_is_used_by_mcp_and_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GRAPHIFY_OUT", raising=False)
    graph_dir = tmp_path / "Doc" / "GoalAnchor-Knowledge-Graph" / "graphify-out"
    servers = antigravity_install._mcp_servers(
        tmp_path,
        with_graphify=True,
        graph_out=graph_dir,
    )
    assert servers["graphify"]["args"][-1] == str(graph_dir.resolve() / "graph.json")
    launcher = antigravity_install._launcher(
        project=tmp_path,
        python="python",
        grants=tmp_path / "grants.sqlite3",
        mode="graphify",
        enforcement="audit",
        graph_out=graph_dir,
    )
    assert "GRAPHIFY_OUT" in launcher
    assert str(graph_dir) in launcher


def test_graph_json_honors_graphify_out_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from goalanchor._antigravity.paths import graph_json

    target = tmp_path / "Doc" / "graphify-out"
    monkeypatch.setenv("GRAPHIFY_OUT", str(target))
    assert graph_json(tmp_path) == target.resolve() / "graph.json"


def test_dry_run_reports_custom_graphify_out(tmp_path: Path) -> None:
    graph_dir = tmp_path / "Doc" / "GoalAnchor-Knowledge-Graph" / "graphify-out"
    result = antigravity_install.install(
        scope="project",
        project=tmp_path,
        with_graphify=True,
        hooks="audit",
        dry_run=True,
        graphify_out=graph_dir,
    )
    assert result["graphify_out"] == str(graph_dir.resolve())
    assert result["graph_json"] == str(graph_dir.resolve() / "graph.json")
    assert not graph_dir.exists()


def test_existing_plugin_graph_path_is_preserved_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GRAPHIFY_OUT", raising=False)
    plugin = tmp_path / ".agents" / "plugins" / "goalanchor"
    plugin.mkdir(parents=True)
    graph = tmp_path / "Doc" / "graphify-out" / "graph.json"
    write_json(
        plugin / "mcp_config.json",
        {"mcpServers": {"graphify": {"args": ["-m", "graphify.serve", str(graph)]}}},
        backup=False,
    )
    result = antigravity_install.install(
        scope="project",
        project=tmp_path,
        with_graphify=True,
        hooks="audit",
        dry_run=True,
    )
    assert result["graphify_out"] == str(graph.parent.resolve())


def test_ensure_graph_passes_graphify_out_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph_dir = tmp_path / "Doc" / "graphify-out"
    calls: list[tuple[list[str], dict[str, str] | None]] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        timeout: int = 300,
        env: dict[str, str] | None = None,
    ) -> tuple[bool, str]:
        calls.append((command, env))
        graph_dir.mkdir(parents=True, exist_ok=True)
        (graph_dir / "graph.json").write_text("{}", encoding="utf-8")
        return True, "ok"

    monkeypatch.setattr(antigravity_install, "_run", fake_run)
    result = antigravity_install._ensure_graph(tmp_path, graph_out=graph_dir)
    assert result["status"] == "built"
    assert result["path"] == str(graph_dir / "graph.json")
    assert calls[0][1] == {"GRAPHIFY_OUT": str(graph_dir)}
