"""Install, verify and uninstall the WorkBuddy integration.

The installer is repo owned: it writes the documents WorkBuddy reads and
nothing else.  Three artefacts are produced.

``settings.json``
    The host's ``hooks`` object gains one ``PreToolUse`` entry that runs the
    gate.  Every other key, every other event and every other entry of the
    same event is preserved, and re-running the installer replaces only
    GoalAnchor's own entry.

The plugin package
    A directory with a ``.codebuddy-plugin/plugin.json`` manifest, an MCP
    declaration and a copy of the portable skill.  It carries no hook
    declaration: the gate runs from ``settings.json``.

The native skill roots
    The portable skill is copied into the user and project ``skills`` roots
    WorkBuddy discovers, so that the skill is natively available.

Nothing here starts WorkBuddy, and nothing is written outside the roots the
caller names.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .. import compat
from .._grants import HOST_ENV
from .._hosts.mcp_json import SERVER_NAME as MCP_SERVER_NAME
from .._hosts.mcp_json import load_json as load_json_object
from .._hosts.mcp_json import merge_servers, write_json
from . import PLUGIN_NAME
from .paths import (
    MARKERS,
    audit_path,
    candidate_grant_stores,
    config_root,
    default_grants_path,
    mcp_config_path,
    plugin_root,
    project_root,
    python_executable,
    skills_root,
    user_scope_interpreter,
)
from .plugin import (
    DEFAULT_MATCHER,
    MANIFEST_DIR,
    MANIFEST_FILE,
    SKILL_DIR,
    hook_events,
    hook_launcher,
    hook_script_name,
    hooks_config,
    pythonpath,
    write_plugin,
    write_text,
)

#: The host this package installs into.
HOST_TARGET = "workbuddy"

#: The skill name WorkBuddy shows for the portable bundle.
SKILL_ID = compat.SKILL_ID

_VALID_ENFORCEMENT = ("audit", "enforce", "off")


def _source_root() -> Path:
    """Return the directory that contains the ``goalanchor`` package."""

    return Path(__file__).resolve().parents[2]


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def _write_json(path: Path, value: Mapping[str, Any], *, backup: bool = True) -> None:
    """Write one JSON object atomically, keeping a ``.bak`` of the old file."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(temporary, path)


def is_goalanchor_entry(entry: Any) -> bool:
    """Return whether one ``hooks`` entry belongs to GoalAnchor."""

    if not isinstance(entry, Mapping):
        return False
    commands: list[str] = []
    inner = entry.get("hooks")
    if isinstance(inner, list):
        for item in inner:
            if isinstance(item, Mapping):
                command = item.get("command")
                if isinstance(command, str):
                    commands.append(command)
    command = entry.get("command")
    if isinstance(command, str):
        commands.append(command)
    return any(marker in text for text in commands for marker in MARKERS)


def merge_hooks(current: Mapping[str, Any], events: Mapping[str, Any]) -> dict[str, Any]:
    """Merge an event map into a ``settings.json`` object.

    *events* maps an event name to the list of entries for that event, the
    inner part of the shape :func:`goalanchor._workbuddy.plugin.hooks_config`
    returns.

    Every other top-level key survives, every other event survives, and the
    other entries of a merged event survive.  GoalAnchor's own entries are
    replaced, so the result does not grow when the installer runs twice.
    """

    merged = dict(current)
    existing = merged.get("hooks")
    if existing is None:
        existing = {}
    if not isinstance(existing, dict):
        raise ValueError("settings.json 'hooks' must be a JSON object")
    updated = dict(existing)
    for event, entries in events.items():
        current_entries = updated.get(event)
        if not isinstance(current_entries, list):
            current_entries = []
        kept = [entry for entry in current_entries if not is_goalanchor_entry(entry)]
        updated[event] = kept + list(entries)
    merged["hooks"] = updated
    return merged


def _settings_command(script: Path) -> str:
    """Return the command WorkBuddy runs for the gate."""

    return f'"{script}"'


def _skill_destination(scope: str, *, root: Path, home: str | Path | None) -> Path:
    """Return the native skills root the skill is copied into."""

    return config_root(scope, project=root, home=home) / "skills"


def _install_skill(
    *,
    scope: str,
    root: Path,
    home: str | Path | None,
    replace_link: bool,
) -> dict[str, Any]:
    """Install the portable skill into one native skill root.

    The destination is passed explicitly so that the skill always lands in
    the same ``skills`` directory the host reads for that scope, even when
    the application points its configuration root somewhere else.
    """

    return compat.install_skill(
        HOST_TARGET,
        scope=scope,
        project_root=root,
        home=home,
        destination=_skill_destination(scope, root=root, home=home),
        force=True,
        replace_link=replace_link,
        dry_run=False,
    )


def install(
    *,
    scope: str = "user",
    project: str | Path | None = None,
    home: str | Path | None = None,
    enforcement: str = "audit",
    matcher: str = DEFAULT_MATCHER,
    with_plugin: bool = True,
    with_skill: bool = True,
    skill_scopes: Sequence[str] = ("user", "project"),
    with_mcp: bool = True,
    mcp_scope: str = "user",
    replace_link: bool = False,
    timeout: int = 30,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install the WorkBuddy integration and return a machine-readable report."""

    if enforcement not in _VALID_ENFORCEMENT:
        raise ValueError("enforcement must be audit, enforce or off")
    if scope not in {"user", "project"}:
        raise ValueError("scope must be 'user' or 'project'")
    if mcp_scope not in {"user", "project", "off"}:
        raise ValueError("mcp_scope must be 'user', 'project' or 'off'")
    for skill_scope in skill_scopes:
        if skill_scope not in {"user", "project"}:
            raise ValueError("skill scopes must be 'user' or 'project'")

    root = project_root(project)
    config = config_root(scope, project=root, home=home)
    settings = config / "settings.json"
    plugin_dir = plugin_root(scope, project=root, home=home)
    grants = default_grants_path(root)
    # A user scope installation lives outside the project, so it must not run
    # on the project's virtual environment: that project can be moved or
    # deleted, and a launcher that cannot start makes the host block every
    # mutating tool call.
    # A user scope installation serves every project of the user, so it may
    # not run on the virtual environment of the checkout it was installed
    # from: that checkout can be moved or deleted, and a launcher whose
    # interpreter is gone cannot start the gate.
    python = python_executable(root) if scope == "project" else user_scope_interpreter(root)
    source_root = _source_root()
    mcp_path = mcp_config_path(mcp_scope, project=root, home=home) if mcp_scope != "off" else None

    plan: dict[str, Any] = {
        "host": HOST_TARGET,
        "scope": scope,
        "project_root": str(root),
        "config_root": str(config),
        "settings_path": str(settings),
        "plugin_dir": str(plugin_dir),
        "skills": [
            str(skills_root(skill_scope, project=root, home=home) / SKILL_ID)
            for skill_scope in skill_scopes
        ],
        "mcp_config_path": str(mcp_path) if mcp_path is not None else None,
        "grants": str(grants),
        "grant_stores_read": [str(store) for store in candidate_grant_stores(root)],
        "audit": str(audit_path(root)),
        "enforcement": enforcement,
        "matcher": matcher,
        "python": python,
        "with_plugin": with_plugin,
        "with_skill": with_skill,
        "with_mcp": with_mcp,
        "mcp_scope": mcp_scope,
        "dry_run": dry_run,
    }
    if dry_run:
        return plan

    report: dict[str, Any] = dict(plan)

    if with_plugin:
        report["plugin"] = write_plugin(
            plugin_dir,
            python=python,
            source_root=source_root,
            project=root,
            matcher=matcher,
            skill_source=compat.find_skill_source() if with_skill else None,
        )
        report["plugin_registry"] = {
            "path": str(plugin_dir.parent / "installed_plugins.json"),
            "registered": False,
            "note": (
                "WorkBuddy's plugin registry is written by its own plugin manager. "
                "The package is written in the documented layout; registering it in the "
                "host registry stays with the host."
            ),
        }
    else:
        report["plugin"] = None

    # The ``settings.json`` entry runs a launcher that lives outside the plugin
    # package: the host's plugin manager may remove that directory while the
    # user hook file stays, and a missing command makes the host block *every*
    # mutating tool call.
    launcher = config / "goalanchor" / hook_script_name()
    # The launcher is rewritten on every install: it carries the enforcement
    # mode, and a launcher that was written once would keep the mode of the
    # first install for ever.
    write_text(
        launcher,
        hook_launcher(
            python=python,
            source_root=source_root,
            project=root,
            enforcement=enforcement,
        ),
    )
    report["hook_launcher"] = str(launcher)

    if enforcement == "off":
        report["settings"] = {"status": "skipped", "reason": "enforcement is off"}
    else:
        current = _read_json(settings)
        hook_config = hooks_config(_settings_command(launcher), matcher=matcher, timeout=timeout)
        merged = merge_hooks(current, hook_events(hook_config))
        changed = merged != current
        if changed:
            _write_json(settings, merged, backup=True)
        report["settings"] = {
            "path": str(settings),
            "changed": changed,
            "events": sorted(merged.get("hooks", {})),
        }

    if with_skill:
        installed: list[dict[str, Any]] = []
        for skill_scope in skill_scopes:
            installed.append(
                _install_skill(
                    scope=skill_scope,
                    root=root,
                    home=home,
                    replace_link=replace_link,
                )
            )
        report["skill"] = installed
    else:
        report["skill"] = []

    if with_mcp and mcp_path is not None:
        current = load_json_object(mcp_path)
        entry = {
            "type": "stdio",
            "command": python,
            "args": ["-m", "goalanchor.mcp_server"],
            "env": {
                "PYTHONPATH": pythonpath(source_root),
                # The MCP server writes into the grant store of the host that
                # starts it.  Without this the server falls back to the
                # default host, and the grant lands in a store this gate
                # never reads - every mutating call would be denied.
                HOST_ENV: HOST_TARGET,
            },
        }
        merged = merge_servers(current, {MCP_SERVER_NAME: entry})
        changed = merged != current
        if changed:
            write_json(mcp_path, merged, backup=True)
        report["mcp"] = {
            "path": str(mcp_path),
            "changed": changed,
            "servers": sorted(merged.get("mcpServers", {})),
        }
    else:
        report["mcp"] = None

    return report


def _mcp_paths(root: Path, home: str | Path | None) -> list[Path]:
    """Return the ``mcp.json`` files the installer may have written.

    ``install`` registers the GoalAnchor MCP server in the scope it is given
    (``--mcp-scope user`` or ``--mcp-scope project``), so both candidates are
    inspected: reading or cleaning only the user scope would leave the other
    one behind.
    """

    return [
        mcp_config_path("user", project=root, home=home),
        mcp_config_path("project", project=root, home=home),
    ]


def _installed_enforcement(launcher: Path) -> str | None:
    """Return the enforcement mode the installed launcher runs with.

    The launcher pins the mode and nothing else, so the mode it carries is
    the mode the gate is actually enforcing.  ``verify`` has to report it:
    a user who switched the gate to ``enforce`` needs to see that the
    switch took effect, and the host never reports the mode itself.
    """

    try:
        source = launcher.read_text(encoding="utf-8")
    except OSError:
        return None
    for mode in ("audit", "enforce", "off"):
        if f"--enforcement {mode}" in source:
            return mode
    return None

def verify(
    *,
    scope: str = "user",
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> dict[str, Any]:
    """Report what the host configuration currently contains."""

    root = project_root(project)
    config = config_root(scope, project=root, home=home)
    settings = config / "settings.json"
    plugin_dir = plugin_root(scope, project=root, home=home)
    manifest = plugin_dir / MANIFEST_DIR / MANIFEST_FILE
    mcp_paths = _mcp_paths(root, home)
    mcp_path = mcp_paths[0]

    checks: dict[str, Any] = {
        "host": HOST_TARGET,
        "scope": scope,
        "project_root": str(root),
        "config_root": str(config),
        "settings": str(settings),
        "settings_exists": settings.is_file(),
        "plugin_dir": str(plugin_dir),
        "plugin_exists": plugin_dir.is_dir(),
        "plugin_manifest": str(manifest),
        "plugin_manifest_exists": manifest.is_file(),
        "plugin_skill": str(plugin_dir / SKILL_DIR / "SKILL.md"),
        "plugin_skill_exists": (plugin_dir / SKILL_DIR / "SKILL.md").is_file(),
        "grants": str(default_grants_path(root)),
        "grant_stores_read": [str(store) for store in candidate_grant_stores(root)],
        "audit": str(audit_path(root)),
        "mcp_config": str(mcp_path),
        "mcp_config_exists": mcp_path.is_file(),
    }

    hook_entries: list[Any] = []
    if settings.is_file():
        current = _read_json(settings)
        hooks = current.get("hooks")
        if isinstance(hooks, dict):
            for entries in hooks.values():
                if isinstance(entries, list):
                    hook_entries.extend(
                        entry for entry in entries if is_goalanchor_entry(entry)
                    )
        checks["settings_keys"] = sorted(current)
        checks["hook_events"] = sorted(hooks) if isinstance(hooks, dict) else []
    checks["goalanchor_hook_entries"] = len(hook_entries)

    if manifest.is_file():
        checks["manifest"] = _read_json(manifest)
    if mcp_path.is_file():
        servers = load_json_object(mcp_path).get("mcpServers")
        checks["mcp_servers"] = sorted(servers) if isinstance(servers, dict) else []
    checks["mcp_configs"] = {
        mcp_scope: {
            "path": str(candidate),
            "exists": candidate.is_file(),
            "servers": sorted(
                (load_json_object(candidate).get("mcpServers") or {})
                if candidate.is_file()
                else {}
            ),
        }
        for mcp_scope, candidate in zip(("user", "project"), mcp_paths, strict=True)
    }

    skill_reports: list[dict[str, Any]] = []
    for skill_scope in ("user", "project"):
        try:
            skill_reports.append(
                compat.check_install(
                    HOST_TARGET,
                    scope=skill_scope,
                    project_root=root,
                    home=home,
                    destination=_skill_destination(skill_scope, root=root, home=home),
                )
            )
        except (FileNotFoundError, ValueError) as exc:
            skill_reports.append({"scope": skill_scope, "error": str(exc)})
    checks["skills"] = skill_reports
    skill_ok = any(report.get("match") is True for report in skill_reports)

    # The gate runs from settings.json and needs its launcher, which lives
    # outside the plugin package so that removing the package cannot leave a
    # broken command behind.
    launcher = config / "goalanchor" / hook_script_name()
    checks["hook_launcher"] = str(launcher)
    checks["hook_launcher_exists"] = launcher.is_file()
    checks["enforcement"] = _installed_enforcement(launcher)
    checks["ok"] = bool(
        checks["settings_exists"]
        and checks["goalanchor_hook_entries"]
        and checks["hook_launcher_exists"]
        and checks["plugin_exists"]
        and checks["plugin_manifest_exists"]
        and skill_ok
    )
    return checks


def uninstall(
    *,
    scope: str = "user",
    project: str | Path | None = None,
    home: str | Path | None = None,
    skill_scopes: Sequence[str] = ("user", "project"),
    with_mcp: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove what :func:`install` added and return a report."""

    root = project_root(project)
    config = config_root(scope, project=root, home=home)
    settings = config / "settings.json"
    plugin_dir = plugin_root(scope, project=root, home=home)

    report: dict[str, Any] = {
        "host": HOST_TARGET,
        "scope": scope,
        "settings_path": str(settings),
        "plugin_dir": str(plugin_dir),
        "dry_run": dry_run,
    }

    if settings.is_file():
        current = _read_json(settings)
        hooks = current.get("hooks")
        removed_entries = 0
        if isinstance(hooks, dict):
            updated: dict[str, Any] = {}
            for event, entries in hooks.items():
                if not isinstance(entries, list):
                    updated[event] = entries
                    continue
                kept = [entry for entry in entries if not is_goalanchor_entry(entry)]
                removed_entries += len(entries) - len(kept)
                if kept:
                    updated[event] = kept
            merged = dict(current)
            if updated:
                merged["hooks"] = updated
            else:
                merged.pop("hooks", None)
        else:
            merged = current
        changed = merged != current
        if changed and not dry_run:
            _write_json(settings, merged, backup=True)
        report["settings"] = {
            "path": str(settings),
            "changed": changed,
            "removed_entries": removed_entries,
        }
    else:
        report["settings"] = {"path": str(settings), "changed": False, "removed_entries": 0}

    removed_plugin = False
    manifest = plugin_dir / MANIFEST_DIR / MANIFEST_FILE
    if plugin_dir.is_dir():
        owned = False
        if manifest.is_file():
            try:
                owned = _read_json(manifest).get("name") == PLUGIN_NAME
            except ValueError:
                owned = False
        if not owned:
            raise ValueError(
                f"refusing to remove {plugin_dir}: it is not a GoalAnchor plugin directory"
            )
        if not dry_run:
            shutil.rmtree(plugin_dir)
            removed_plugin = True
    report["plugin"] = {
        "path": str(plugin_dir),
        "removed": removed_plugin,
        "would_remove": bool(plugin_dir.is_dir()),
    }

    # The gate launcher lives outside the plugin package so that removing the
    # package cannot leave a broken command behind in settings.json.
    launcher = config / "goalanchor" / hook_script_name()
    removed_launcher = False
    if launcher.is_file() and not launcher.is_symlink():
        if not dry_run:
            launcher.unlink()
            parent = launcher.parent
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
            removed_launcher = True
    report["hook_launcher"] = {
        "path": str(launcher),
        "removed": removed_launcher,
        "would_remove": launcher.is_file(),
    }

    skills: list[dict[str, Any]] = []
    for skill_scope in skill_scopes:
        try:
            skills.append(
                compat.uninstall_skill(
                    HOST_TARGET,
                    scope=skill_scope,
                    project_root=root,
                    home=home,
                    destination=_skill_destination(skill_scope, root=root, home=home),
                    dry_run=dry_run,
                )
            )
        except (FileNotFoundError, ValueError) as exc:
            skills.append({"scope": skill_scope, "error": str(exc)})
    report["skills"] = skills

    if with_mcp:
        removed_paths: list[dict[str, Any]] = []
        for candidate in _mcp_paths(root, home):
            if not candidate.is_file():
                continue
            current = load_json_object(candidate)
            servers = current.get("mcpServers")
            if not isinstance(servers, dict) or MCP_SERVER_NAME not in servers:
                continue
            updated = dict(servers)
            del updated[MCP_SERVER_NAME]
            merged = dict(current)
            merged["mcpServers"] = updated
            if not dry_run:
                write_json(candidate, merged, backup=True)
                removed_paths.append({"path": str(candidate), "removed": True})
            else:
                removed_paths.append({"path": str(candidate), "removed": False, "would_remove": True})
        report["mcp"] = {
            "path": str(_mcp_paths(root, home)[0]),
            "removed": bool(removed_paths),
            "paths": removed_paths,
        }
    else:
        report["mcp"] = None

    return report


__all__ = [
    "HOST_TARGET",
    "install",
    "is_goalanchor_entry",
    "merge_hooks",
    "uninstall",
    "verify",
]
