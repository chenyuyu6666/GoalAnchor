"""Install GoalAnchor into StepCode as a native integration.

The installer writes four things:

* the guard extension, so a mutating tool call needs an exact one-time grant;
  the enforcement mode decides whether a missing grant is blocked (``enforce``)
  or only recorded (``audit``);
* the three review subagent profiles, so StepCode's own ``subagent`` tool can
  run the GoalAnchor review roles;
* the plugin package (``step.plugin.json`` plus the portable Skill);
* the MCP server declaration in the host ``config.toml``.

Nothing is written through a symbolic link and every file is written
atomically with a ``.bak`` of the previous content.
"""

from __future__ import annotations

import json
import shutil
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .._hosts.stepcode import SERVER_NAME, merge_mcp_server, register_stepcode, write_text
from . import paths as stepcode_paths
from .agents import render_profiles
from .guard import ENFORCEMENT_MODES, render_extension
from .paths import PLUGIN_ID
from .plugin import PLUGIN_FILE, SKILLS_DIR, render_manifest

PLUGIN_DESCRIPTION = (
    "GoalAnchor: the portable guard for a formed plan, patch or agent conclusion "
    "before investigation or execution."
)

#: The environment variable the MCP server reads to learn which host it
#: serves.  Every host keeps its own grant store, so a server that does not
#: know its host issues the grants into a store the host's gate never reads.
HOST_ENVIRONMENT = "GOALANCHOR_HOST"

#: The host key this adapter writes into the MCP server environment.
HOST_KEY = "stepcode"


def python_executable(root: str | Path | None = None) -> str:
    """Return the interpreter that runs the GoalAnchor MCP server."""

    base = stepcode_paths.config_root().parent
    candidates = (
        base / ".venv" / "Scripts" / "python.exe",
        base / ".venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def _write_text(path: Path, text: str, *, dry_run: bool, backup: bool = True) -> bool:
    if not dry_run:
        write_text(path, text, backup=backup)
    return True


def _write_json(path: Path, value: Any, *, dry_run: bool, backup: bool = True) -> bool:
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return _write_text(path, payload, dry_run=dry_run, backup=backup)


def install(
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
    skill_source: str | Path | None = None,
    python: str | None = None,
    enforcement: str = "audit",
    with_guard: bool = True,
    with_agents: bool = True,
    with_plugin: bool = True,
    with_mcp: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install the GoalAnchor native integration into StepCode."""

    if scope not in {"user", "project"}:
        raise ValueError("scope must be 'user' or 'project'")
    if enforcement not in ENFORCEMENT_MODES:
        raise ValueError(f"enforcement must be one of: {', '.join(ENFORCEMENT_MODES)}")

    home_path = Path(home).expanduser() if home is not None else Path.home()
    config_root = stepcode_paths.config_root(home_path)
    if scope == "project":
        if project_root is None:
            raise ValueError("project scope requires project_root")
        root = Path(project_root)
        extensions_dir = stepcode_paths.project_extensions_dir(root)
        agents_dir = stepcode_paths.project_agents_dir(root)
        plugin_dir = stepcode_paths.project_root_of(root) / "plugins" / PLUGIN_ID
        config_file = stepcode_paths.project_root_of(root) / "config.toml"
    else:
        extensions_dir = stepcode_paths.extensions_dir(home_path)
        agents_dir = stepcode_paths.agents_dir(home_path)
        plugin_dir = stepcode_paths.plugin_dir(home_path)
        config_file = config_root / "config.toml"

    interpreter = python or python_executable()
    store = stepcode_paths.grants_path(project_root)
    written: list[str] = []
    skipped: list[str] = []

    if with_guard:
        extension = extensions_dir / stepcode_paths.EXTENSION_FILE
        source = render_extension(
            python=interpreter,
            # The store is resolved at runtime from the host's working
            # directory, so one user scope installation serves every project.
            store_path=None,
            version=_version(),
            enforcement=enforcement,
        )
        if dry_run:
            written.append(str(extension))
        else:
            extension.parent.mkdir(parents=True, exist_ok=True)
            _write_text(extension, source, dry_run=False)
            written.append(str(extension))
    else:
        skipped.append("guard extension")

    if with_agents:
        for name, body in render_profiles().items():
            profile = agents_dir / name
            if dry_run:
                written.append(str(profile))
                continue
            profile.parent.mkdir(parents=True, exist_ok=True)
            _write_text(profile, body, dry_run=False)
            written.append(str(profile))
    else:
        skipped.append("review subagent profiles")

    if with_plugin:
        manifest = render_manifest(version=_version(), description=PLUGIN_DESCRIPTION)
        manifest_path = plugin_dir / PLUGIN_FILE
        skill_source_dir = _skill_source(skill_source)
        skill_target = plugin_dir / SKILLS_DIR / "goalanchor"
        if dry_run:
            written.append(str(manifest_path))
            written.append(str(skill_target))
        else:
            _write_json(manifest_path, manifest, dry_run=False)
            if skill_target.exists() or skill_target.is_symlink():
                shutil.rmtree(skill_target, ignore_errors=True)
            shutil.copytree(skill_source_dir, skill_target)
            written.append(str(manifest_path))
    else:
        skipped.append("plugin package")

    mcp_result: dict[str, Any] | None = None
    if with_mcp:
        mcp_result = register_stepcode(
            config_file,
            python=interpreter,
            skill_root=None,
            dry_run=dry_run,
        )
        mcp_result = _name_the_host(config_file, mcp_result, dry_run=dry_run)

    return {
        "host": "stepcode",
        "scope": scope,
        "dry_run": dry_run,
        "config_path": str(config_file),
        "extension": str(extensions_dir / stepcode_paths.EXTENSION_FILE),
        "agents_dir": str(agents_dir),
        "plugin_dir": str(plugin_dir),
        "grants_path": str(store),
        "grant_stores_read": [str(path) for path in stepcode_paths.candidate_grant_stores()],
        "grants_resolution": (
            "runtime: the guard resolves the store from the working directory of "
            "the host, so one installation serves every project"
        ),
        "enforcement": enforcement,
        "python": interpreter,
        "written": written,
        "skipped": skipped,
        "mcp": mcp_result,
    }


def _name_the_host(config_file: Path, result: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    """Name this host in the MCP server entry.

    The MCP server issues the grants for one host, and every host keeps its
    own grant store.  A server that does not know its host issues the
    grants into another host's store, and the gate of this host never reads
    them: every operation would be denied although it was approved.  The
    host is therefore named in the environment of the server entry.
    """

    text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""
    try:
        document = tomllib.loads(text) if text.strip() else {}
    except tomllib.TOMLDecodeError:
        return result
    servers = document.get("mcp_servers")
    entry = servers.get(SERVER_NAME) if isinstance(servers, Mapping) else None
    if not isinstance(entry, Mapping):
        return result
    environment = dict(entry.get("env") or {})
    environment[HOST_ENVIRONMENT] = HOST_KEY
    merged = merge_mcp_server(
        text,
        SERVER_NAME,
        {**entry, "env": environment},
    )
    if merged != text and not dry_run:
        write_text(config_file, merged)
    return {**result, "host_environment": environment}


def verify(
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
) -> dict[str, Any]:
    """Report what of the GoalAnchor integration StepCode currently has."""

    home_path = Path(home).expanduser() if home is not None else Path.home()
    if scope == "project" and project_root is not None:
        extensions_dir = stepcode_paths.project_extensions_dir(project_root)
        agents_dir = stepcode_paths.project_agents_dir(project_root)
        plugin_dir = stepcode_paths.project_root_of(project_root) / "plugins" / PLUGIN_ID
        config_file = stepcode_paths.project_root_of(project_root) / "config.toml"
    else:
        extensions_dir = stepcode_paths.extensions_dir(home_path)
        agents_dir = stepcode_paths.agents_dir(home_path)
        plugin_dir = stepcode_paths.plugin_dir(home_path)
        config_file = stepcode_paths.config_root(home_path) / "config.toml"

    extension = extensions_dir / stepcode_paths.EXTENSION_FILE
    profiles = sorted(path.name for path in agents_dir.glob("*.md")) if agents_dir.is_dir() else []
    manifest = plugin_dir / PLUGIN_FILE
    config_text = config_file.read_text(encoding="utf-8") if config_file.is_file() else ""
    return {
        "host": "stepcode",
        "scope": scope,
        "extension": str(extension),
        "extension_installed": extension.is_file(),
        "enforcement": _installed_enforcement(extension),
        "agents_dir": str(agents_dir),
        "agent_profiles": profiles,
        "plugin_dir": str(plugin_dir),
        "plugin_manifest": str(manifest),
        "plugin_installed": manifest.is_file(),
        "config_path": str(config_file),
        "mcp_registered": "mcp_servers.goalanchor" in config_text,
    }


def _installed_enforcement(extension: Path) -> str | None:
    """Return the enforcement mode the installed extension runs in."""

    if not extension.is_file():
        return None
    try:
        source = extension.read_text(encoding="utf-8")
    except OSError:
        return None
    for mode in ENFORCEMENT_MODES:
        if f"const ENFORCEMENT = {json.dumps(mode)}" in source:
            return mode
    return None


def uninstall(
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove the GoalAnchor files this installer owns."""

    home_path = Path(home).expanduser() if home is not None else Path.home()
    if scope == "project" and project_root is not None:
        extensions_dir = stepcode_paths.project_extensions_dir(project_root)
        agents_dir = stepcode_paths.project_agents_dir(project_root)
        plugin_dir = stepcode_paths.project_root_of(project_root) / "plugins" / PLUGIN_ID
    else:
        extensions_dir = stepcode_paths.extensions_dir(home_path)
        agents_dir = stepcode_paths.agents_dir(home_path)
        plugin_dir = stepcode_paths.plugin_dir(home_path)

    removed: list[str] = []
    kept: list[str] = []
    extension = extensions_dir / stepcode_paths.EXTENSION_FILE
    if extension.is_file() and not extension.is_symlink():
        removed.append(str(extension))
        if not dry_run:
            extension.unlink()
    else:
        kept.append(str(extension))
    for name in render_profiles():
        profile = agents_dir / name
        if profile.is_file() and not profile.is_symlink():
            removed.append(str(profile))
            if not dry_run:
                profile.unlink()
        else:
            kept.append(str(profile))
    if plugin_dir.is_dir() and not plugin_dir.is_symlink():
        removed.append(str(plugin_dir))
        if not dry_run:
            shutil.rmtree(plugin_dir, ignore_errors=True)
    else:
        kept.append(str(plugin_dir))
    return {"host": "stepcode", "scope": scope, "dry_run": dry_run, "removed": removed, "kept": kept}


def _skill_source(source: str | Path | None = None) -> Path:
    from ..compat import find_skill_source

    return find_skill_source(source)


def _version() -> str:
    from .._version import __version__

    return __version__
