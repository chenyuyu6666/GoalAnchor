"""Install GoalAnchor and Graphify assets for Antigravity.

The installer is deliberately repo-owned. Graphify 0.9.129 installs its Skill
and project rules but does not write MCP configuration; its suggested
``~/.gemini/antigravity/mcp_config.json`` path is not the Antigravity 2.39
configuration root. This module writes the documented locations:

* project scope: ``<repo>/.agents/plugins/goalanchor/`` (plugin
  ``mcp_config.json`` + ``hooks.json`` + rules + launchers)
* workspace mirror: ``<workspace>/.agents/plugins/goalanchor/`` when
  ``--workspace-root`` is provided; the launchers still point at the code repo
* user scope: ``~/.gemini/config/plugins/goalanchor/``
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .._version import __version__
from ..compat import install_skill
from . import PLUGIN_NAME
from .mcp_config import load_json, remove_servers, write_json
from .paths import (
    agy_executable,
    audit_path,
    grants_path,
    graph_json,
    graphify_executable,
    graphify_out_dir,
    plugin_root,
    project_root,
    python_executable,
    user_config_root,
    uv_executable,
    workspace_plugin_root,
)

_ASSETS = Path(__file__).parent / "plugin"
_WINDOWS = os.name == "nt"
_SOURCE_ROOT = Path(__file__).resolve().parents[2]


def _pythonpath(project: Path) -> str:
    parts = [str(_SOURCE_ROOT)]
    if project.resolve() != _SOURCE_ROOT:
        parts.append(str(project))
    return os.pathsep.join(parts)
_MATCHER = (
    "run_command|execute_command|write_file|write_to_file|create_file|"
    "replace_file_content|multi_replace_file_content|edit_file|delete_file|rename_file"
)


def _script_name(mode: str) -> str:
    suffix = ".cmd" if _WINDOWS else ".sh"
    return f"{mode}-hook{suffix}"


def _hook_command(mode: str) -> str:
    script = _script_name(mode)
    return f".\\scripts\\{script}" if _WINDOWS else f"./scripts/{script}"


def _write_script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    if not _WINDOWS:
        path.chmod(0o755)


def _launcher(
    *,
    project: Path,
    python: str,
    grants: Path,
    mode: str,
    enforcement: str,
    graph_out: Path | None = None,
) -> str:
    args = f"--mode {mode}"
    if mode == "gate":
        args += f" --enforcement {enforcement}"
    if _WINDOWS:
        graph_line = f'set "GRAPHIFY_OUT={graph_out}"\n' if graph_out is not None else ""
        return (
            "@echo off\n"
            "setlocal\n"
            f'set "PYTHONPATH={_pythonpath(project)};%PYTHONPATH%"\n'
            f'set "GOALANCHOR_ANTIGRAVITY_ROOT={project}"\n'
            f'set "GOALANCHOR_ANTIGRAVITY_GRANTS={grants}"\n'
            f"{graph_line}"
            f'"{python}" -m goalanchor._antigravity.hook {args}\n'
        )
    graph_line = (
        f"export GRAPHIFY_OUT={shlex.quote(str(graph_out))}\n" if graph_out is not None else ""
    )
    return (
        "#!/bin/sh\n"
        f"export PYTHONPATH={shlex.quote(_pythonpath(project))}:\"${{PYTHONPATH:-}}\"\n"
        f"export GOALANCHOR_ANTIGRAVITY_ROOT={shlex.quote(str(project))}\n"
        f"export GOALANCHOR_ANTIGRAVITY_GRANTS={shlex.quote(str(grants))}\n"
        f"{graph_line}"
        f"exec {shlex.quote(python)} -m goalanchor._antigravity.hook {args}\n"
    )


def _mcp_servers(
    project: Path,
    *,
    with_graphify: bool,
    graph_out: Path | None = None,
) -> dict[str, dict[str, Any]]:
    python = python_executable(project)
    servers: dict[str, dict[str, Any]] = {
        "goalanchor": {
            "command": python,
            "args": ["-m", "goalanchor.mcp_server"],
            "env": {
                "PYTHONPATH": _pythonpath(project),
                "GOALANCHOR_ANTIGRAVITY_GRANTS": str(grants_path(project)),
            },
            "disabled": False,
        }
    }
    if with_graphify:
        graph = graph_json(project, override=graph_out)
        servers["graphify"] = {
            "command": uv_executable(),
            "args": [
                "run",
                "--no-project",
                "--with",
                "graphifyy==0.9.129",
                "--with",
                "mcp",
                "--",
                "python",
                "-m",
                "graphify.serve",
                str(graph),
            ],
            "env": {},
            "disabled": False,
        }
    return servers


def _hooks_config(*, with_graphify: bool, hooks: str) -> dict[str, Any]:
    config: dict[str, Any] = {}
    if hooks != "off":
        config["goalanchor-gate"] = {
            "PreToolUse": [
                {
                    "matcher": _MATCHER,
                    "hooks": [
                        {
                            "type": "command",
                            "command": _hook_command("goalanchor"),
                            "timeout": 30,
                        }
                    ],
                }
            ]
        }
    if with_graphify:
        config["graphify-session"] = {
            "SessionStart": [
                {
                    "type": "command",
                    "command": _hook_command("graphify"),
                    "timeout": 60,
                }
            ]
        }
        config["graphify-reminder"] = {
            "PreInvocation": [
                {
                    "type": "command",
                    "command": _hook_command("graphify"),
                    "timeout": 10,
                }
            ]
        }
    return config


def _copy_assets(plugin: Path) -> None:
    if not _ASSETS.is_dir():
        raise FileNotFoundError(f"missing Antigravity plugin assets: {_ASSETS}")
    shutil.copytree(_ASSETS, plugin, dirs_exist_ok=True)
    manifest_path = plugin / "plugin.json"
    manifest = load_json(manifest_path)
    manifest["version"] = __version__
    write_json(manifest_path, manifest, backup=False)


def _run(
    command: list[str],
    *,
    cwd: Path,
    timeout: int = 300,
    env: Mapping[str, str] | None = None,
) -> tuple[bool, str]:
    run_env = None
    if env:
        run_env = os.environ.copy()
        run_env.update(env)
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env=run_env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return completed.returncode == 0, completed.stdout.strip()


def _configured_graph_json(mcp_config: Path) -> Path | None:
    """Return the graph.json path already configured for the graphify MCP."""

    if not mcp_config.is_file():
        return None
    try:
        servers = load_json(mcp_config).get("mcpServers")
    except (OSError, ValueError):
        return None
    graphify = servers.get("graphify") if isinstance(servers, Mapping) else None
    args = graphify.get("args") if isinstance(graphify, Mapping) else None
    if isinstance(args, list):
        for item in reversed(args):
            if isinstance(item, str) and item.endswith("graph.json"):
                return Path(item)
    return None


def _resolve_graph_out(
    root: Path,
    mcp_config: Path,
    graphify_out: str | Path | None,
) -> Path:
    if graphify_out is not None:
        return graphify_out_dir(root, override=graphify_out)
    if os.environ.get("GRAPHIFY_OUT", "").strip():
        return graphify_out_dir(root)
    configured = _configured_graph_json(mcp_config)
    if configured is not None:
        return configured.parent
    return graphify_out_dir(root)


def _ensure_graph(project: Path, *, graph_out: Path | None = None) -> dict[str, Any]:
    graph_dir = graph_out if graph_out is not None else graphify_out_dir(project)
    graph = graph_dir / "graph.json"
    if graph.is_file():
        return {"status": "present", "path": str(graph)}
    graphify = graphify_executable()
    env = {"GRAPHIFY_OUT": str(graph_dir)}
    extract_ok, extract_output = _run(
        [graphify, "extract", ".", "--code-only", "--no-cluster", "--force"],
        cwd=project,
        timeout=300,
        env=env,
    )
    cluster_ok = False
    cluster_output = ""
    if extract_ok:
        cluster_ok, cluster_output = _run(
            [graphify, "cluster-only", ".", "--no-label"],
            cwd=project,
            timeout=180,
            env=env,
        )
    return {
        "status": "built" if cluster_ok else "failed",
        "path": str(graph),
        "extract_ok": extract_ok,
        "cluster_ok": cluster_ok,
        "output": "\n".join(part for part in (extract_output, cluster_output) if part)[-2000:],
    }


def _install_graphify(project: Path, *, graph_out: Path | None = None) -> dict[str, Any]:
    graphify = graphify_executable()
    # Graphify 0.9.129 overwrites hand-edited project rules with its packaged
    # always-on rule. Preserve an existing local rule/workflow; a fresh project
    # still gets Graphify's generated files.
    preserved: dict[str, bytes] = {}
    for relative in (Path(".agents") / "rules" / "graphify.md",
                     Path(".agents") / "workflows" / "graphify.md"):
        path = project / relative
        if path.is_file():
            preserved[str(relative)] = path.read_bytes()
    installed, output = _run([graphify, "antigravity", "install"], cwd=project, timeout=180)
    for rel, content in preserved.items():
        path = project / rel
        if not path.is_file() or path.read_bytes() != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    graph = _ensure_graph(project, graph_out=graph_out)
    return {
        "install_ok": installed,
        "install_output": output[-2000:],
        "graph": graph,
        "preserved_local_rules": sorted(preserved),
    }


def _looks_like_ours(name: str, entry: Any) -> bool:
    if not isinstance(entry, Mapping):
        return False
    command = entry.get("command")
    args = entry.get("args")
    text = " ".join(
        [command if isinstance(command, str) else ""]
        + [item for item in args if isinstance(item, str)] if isinstance(args, list) else []
    )
    if name == "goalanchor":
        return "goalanchor" in text and "mcp_server" in text
    if name == "graphify":
        return "graphify" in text and "serve" in text
    return False


def _assert_owned_plugin(path: Path) -> None:
    """Refuse to touch a directory that is not this installer's plugin."""

    marker = path / "plugin.json"
    if not marker.is_file():
        raise ValueError(f"refusing to remove unrecognized plugin directory: {path}")
    manifest = load_json(marker)
    if manifest.get("name") != PLUGIN_NAME:
        raise ValueError(f"refusing to remove plugin not owned by GoalAnchor: {path}")


def _mirror_plugin(source: Path, target: Path) -> dict[str, Any]:
    """Copy the generated plugin into the IDE's workspace root.

    The workspace root is deliberately not passed through ``project_root``: an
    IDE may open an outer folder while the Git/Python repository lives in a
    nested folder.  The plugin's absolute launcher/MCP paths still point at the
    code repository, so the copy remains self-contained.
    """

    if source.resolve() == target.resolve():
        return {"status": "same", "path": str(target)}
    existed = target.exists()
    if existed and any(target.iterdir()):
        _assert_owned_plugin(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Overwrite in place instead of removing the directory: the running IDE may
    # hold the plugin directory as an MCP server cwd, which locks it on Windows.
    shutil.copytree(source, target, dirs_exist_ok=True)
    return {"status": "updated" if existed else "copied", "path": str(target)}


def _migrate_global(project: Path) -> dict[str, Any]:
    path = user_config_root() / "mcp_config.json"
    if not path.is_file():
        return {"removed": [], "path": str(path)}
    current = load_json(path)
    entries = current.get("mcpServers")
    names = {
        name
        for name, entry in (entries.items() if isinstance(entries, dict) else [])
        if _looks_like_ours(name, entry)
    }
    updated, removed = remove_servers(current, names)
    if removed:
        write_json(path, updated)
    return {"removed": removed, "path": str(path)}


def install(
    *,
    scope: str = "project",
    project: str | Path | None = None,
    workspace_root: str | Path | None = None,
    with_graphify: bool = True,
    hooks: str = "audit",
    migrate_global: bool = False,
    dry_run: bool = False,
    graphify_out: str | Path | None = None,
) -> dict[str, Any]:
    if hooks not in {"audit", "enforce", "off"}:
        raise ValueError("hooks must be audit, enforce, or off")
    if scope == "user" and workspace_root is not None:
        raise ValueError("workspace_root is only valid with project scope")
    root = project_root(project)
    plugin = plugin_root(scope, project=root)
    workspace = Path(workspace_root).expanduser().resolve() if workspace_root is not None else None
    workspace_plugin = workspace_plugin_root(workspace) if workspace is not None else None
    python = python_executable(root)
    grant_path = grants_path(root)
    graph_dir = _resolve_graph_out(root, plugin / "mcp_config.json", graphify_out)
    servers = _mcp_servers(root, with_graphify=with_graphify, graph_out=graph_dir)
    hook_config = _hooks_config(with_graphify=with_graphify, hooks=hooks)
    plan = {
        "scope": scope,
        "project_root": str(root),
        "plugin_dir": str(plugin),
        "mcp_config": str(plugin / "mcp_config.json"),
        "grants": str(grant_path),
        "servers": sorted(servers),
        "hooks": hooks,
        "with_graphify": with_graphify,
        "graphify_out": str(graph_dir) if with_graphify else None,
        "graph_json": str(graph_dir / "graph.json") if with_graphify else None,
        "workspace_root": str(workspace) if workspace is not None else None,
        "workspace_plugin_dir": str(workspace_plugin) if workspace_plugin is not None else None,
        "workspace_mcp_config": (
            str(workspace_plugin / "mcp_config.json") if workspace_plugin is not None else None
        ),
        "workspace_skill": (
            str(workspace / ".agents" / "skills" / "goalanchor") if workspace is not None else None
        ),
    }
    if dry_run:
        return {"dry_run": True, **plan}

    skill = install_skill(
        "antigravity",
        scope=scope,
        project_root=root,
        force=True,
        dry_run=False,
    )
    _copy_assets(plugin)
    write_json(plugin / "mcp_config.json", {"mcpServers": servers}, backup=False)
    write_json(plugin / "hooks.json", hook_config, backup=False)
    _write_script(
        plugin / "scripts" / _script_name("goalanchor"),
        _launcher(
            project=root,
            python=python,
            grants=grant_path,
            mode="gate",
            enforcement=hooks,
        ),
    )
    _write_script(
        plugin / "scripts" / _script_name("graphify"),
        _launcher(
            project=root,
            python=python,
            grants=grant_path,
            mode="graphify",
            enforcement=hooks,
            graph_out=graph_dir if with_graphify else None,
        ),
    )
    rules = plugin / "rules" / "AGENTS.md"
    installed_mode = (
        f"\n\n## Installed mode\n\n- Enforcement: `{hooks}`\n"
        f"- Graphify: `{'enabled' if with_graphify else 'disabled'}`\n"
    )
    if with_graphify:
        installed_mode += f"- Graphify output: `{graph_dir}`\n"
    installed_mode += f"- Project: `{root}`\n"
    rules.write_text(
        rules.read_text(encoding="utf-8") + installed_mode,
        encoding="utf-8",
    )
    validation_ok, validation_output = _run(
        [agy_executable(), "plugin", "validate", "--strict", "--json", str(plugin)],
        cwd=root,
        timeout=60,
    )
    workspace_report: dict[str, Any] | None = None
    if workspace is not None and workspace_plugin is not None:
        if workspace.resolve() == root.resolve():
            workspace_report = {
                "root": str(workspace),
                "plugin_dir": str(workspace_plugin),
                "mirror": {"status": "same", "path": str(workspace_plugin)},
                "plugin_validation": {"ok": validation_ok, "output": validation_output[-4000:]},
                "skill": skill,
            }
        else:
            mirror = _mirror_plugin(plugin, workspace_plugin)
            workspace_skill = install_skill(
                "antigravity",
                scope="project",
                project_root=workspace,
                force=True,
                dry_run=False,
            )
            workspace_validation_ok, workspace_validation_output = _run(
                [
                    agy_executable(),
                    "plugin",
                    "validate",
                    "--strict",
                    "--json",
                    str(workspace_plugin),
                ],
                cwd=root,
                timeout=60,
            )
            workspace_report = {
                "root": str(workspace),
                "plugin_dir": str(workspace_plugin),
                "mcp_config": str(workspace_plugin / "mcp_config.json"),
                "mirror": mirror,
                "plugin_validation": {
                    "ok": workspace_validation_ok,
                    "output": workspace_validation_output[-4000:],
                },
                "skill": workspace_skill,
            }
    graphify_report = _install_graphify(root, graph_out=graph_dir) if with_graphify else None
    migration = _migrate_global(root) if migrate_global else None
    duplicate_global: list[str] = []
    if not migrate_global:
        global_path = user_config_root() / "mcp_config.json"
        if global_path.is_file():
            entries = load_json(global_path).get("mcpServers")
            if isinstance(entries, dict):
                duplicate_global = sorted(
                    name for name, entry in entries.items() if _looks_like_ours(name, entry)
                )
    report: dict[str, Any] = {
        **plan,
        "skill": skill,
        "workspace": workspace_report,
        "plugin_validation": {
            "ok": validation_ok,
            "output": validation_output[-4000:],
        },
        "graphify": graphify_report,
        "migration": migration,
        "duplicate_global_servers": duplicate_global,
        "warnings": [],
    }
    if not validation_ok:
        report["warnings"].append("agy plugin validate --strict failed")
    if workspace_report is not None and not workspace_report.get("plugin_validation", {}).get("ok", False):
        report["warnings"].append("workspace plugin validation failed")
    if duplicate_global:
        report["warnings"].append(
            "global mcp_config.json still contains GoalAnchor/Graphify entries; "
            "use --migrate-global to remove the duplicates"
        )
    return report


def verify(
    *,
    scope: str = "project",
    project: str | Path | None = None,
    workspace_root: str | Path | None = None,
    live: bool = False,
    graphify_out: str | Path | None = None,
) -> dict[str, Any]:
    if scope == "user" and workspace_root is not None:
        raise ValueError("workspace_root is only valid with project scope")
    root = project_root(project)
    plugin = plugin_root(scope, project=root)
    workspace = Path(workspace_root).expanduser().resolve() if workspace_root is not None else None
    workspace_plugin = workspace_plugin_root(workspace) if workspace is not None else None
    manifest = plugin / "plugin.json"
    mcp = plugin / "mcp_config.json"
    hooks = plugin / "hooks.json"
    graph_dir = _resolve_graph_out(root, mcp, graphify_out)
    graph_path = graph_dir / "graph.json"
    checks: dict[str, Any] = {
        "project_root": str(root),
        "plugin_dir": str(plugin),
        "plugin_exists": plugin.is_dir(),
        "plugin_manifest": manifest.is_file(),
        "mcp_config": mcp.is_file(),
        "hooks_config": hooks.is_file(),
        "graph": graph_path.is_file(),
        "graphify_out": str(graph_dir),
        "graph_json": str(graph_path),
        "grants_path": str(grants_path(root)),
        "audit_path": str(audit_path(root)),
        "workspace_root": str(workspace) if workspace is not None else None,
        "workspace_plugin_dir": str(workspace_plugin) if workspace_plugin is not None else None,
    }
    if manifest.is_file():
        checks["manifest"] = load_json(manifest)
    if mcp.is_file():
        checks["mcp_servers"] = sorted(load_json(mcp).get("mcpServers", {}))
    if hooks.is_file():
        checks["hook_names"] = sorted(load_json(hooks))
    validation_ok, validation_output = _run(
        [agy_executable(), "plugin", "validate", "--strict", "--json", str(plugin)],
        cwd=root,
        timeout=60,
    )
    checks["plugin_validation"] = {"ok": validation_ok, "output": validation_output[-4000:]}
    workspace_ok = True
    if workspace is not None and workspace_plugin is not None:
        workspace_manifest = workspace_plugin / "plugin.json"
        workspace_mcp = workspace_plugin / "mcp_config.json"
        workspace_hooks = workspace_plugin / "hooks.json"
        workspace_skill = workspace / ".agents" / "skills" / "goalanchor" / "SKILL.md"
        checks.update(
            {
                "workspace_plugin_exists": workspace_plugin.is_dir(),
                "workspace_plugin_manifest": workspace_manifest.is_file(),
                "workspace_mcp_config": workspace_mcp.is_file(),
                "workspace_hooks_config": workspace_hooks.is_file(),
                "workspace_skill": workspace_skill.is_file(),
            }
        )
        if workspace_manifest.is_file():
            checks["workspace_manifest"] = load_json(workspace_manifest)
        if workspace_mcp.is_file():
            checks["workspace_mcp_servers"] = sorted(load_json(workspace_mcp).get("mcpServers", {}))
        if workspace_hooks.is_file():
            checks["workspace_hook_names"] = sorted(load_json(workspace_hooks))
        workspace_validation_ok, workspace_validation_output = _run(
            [
                agy_executable(),
                "plugin",
                "validate",
                "--strict",
                "--json",
                str(workspace_plugin),
            ],
            cwd=root,
            timeout=60,
        )
        checks["workspace_plugin_validation"] = {
            "ok": workspace_validation_ok,
            "output": workspace_validation_output[-4000:],
        }
        workspace_ok = bool(
            checks["workspace_plugin_exists"]
            and checks["workspace_plugin_manifest"]
            and checks["workspace_mcp_config"]
            and checks["workspace_hooks_config"]
            and checks["workspace_skill"]
            and workspace_validation_ok
        )
    if live:
        checks["live"] = _live_check(root)
    checks["ok"] = bool(
        checks["plugin_exists"]
        and checks["plugin_manifest"]
        and checks["mcp_config"]
        and checks["hooks_config"]
        and checks["graph"]
        and validation_ok
        and workspace_ok
    )
    return checks


def _live_check(root: Path) -> dict[str, Any]:
    """Run the two MCP tools through the Antigravity CLI."""

    agy = agy_executable()
    checks: dict[str, Any] = {}
    for name, prompt in (
        (
            "goalanchor",
            "Use the MCP tool goalanchor_capabilities and report the version and gate count.",
        ),
        (
            "graphify",
            "Use the MCP tool graphify_graph_stats and report nodes, edges, and communities.",
        ),
    ):
        ok, output = _run(
            [
                agy,
                "-p",
                prompt,
                "--model",
                "claude-sonnet-5-5-high",
                "--settings",
                '{"permissions":{"allow":["mcp(*)"]}}',
            ],
            cwd=root,
            timeout=180,
        )
        checks[name] = {"ok": ok, "output": output[-2000:]}
    return checks


def uninstall(
    *,
    scope: str = "project",
    project: str | Path | None = None,
    workspace_root: str | Path | None = None,
) -> dict[str, Any]:
    if scope == "user" and workspace_root is not None:
        raise ValueError("workspace_root is only valid with project scope")
    root = project_root(project)
    plugin = plugin_root(scope, project=root)
    workspace = Path(workspace_root).expanduser().resolve() if workspace_root is not None else None
    workspace_plugin = workspace_plugin_root(workspace) if workspace is not None else None
    targets: list[Path] = []
    if plugin.is_dir():
        targets.append(plugin)
    if (
        workspace_plugin is not None
        and workspace_plugin.resolve() != plugin.resolve()
        and workspace_plugin.is_dir()
    ):
        targets.append(workspace_plugin)
    for target in targets:
        _assert_owned_plugin(target)
    for target in targets:
        shutil.rmtree(target)
    return {
        "removed": plugin in targets,
        "plugin_dir": str(plugin),
        "workspace_removed": workspace_plugin in targets if workspace_plugin is not None else False,
        "workspace_plugin_dir": str(workspace_plugin) if workspace_plugin is not None else None,
    }
