"""Install GoalAnchor into MiniMax Code as a native integration.

The installer writes four things:

* the plugin package (``<DATA_DIR>/plugins/goalanchor``) with the MiniMax
  Plugin V1 manifest, the MCP server declaration, the session-start hook, the
  portable Skill and GoalAnchor-owned icons;
* the user hook file (``<DATA_DIR>/hooks.json``) with the PreToolUse gate;
* the Skill in the ``agent-user`` skill root, so MiniMax Code discovers
  ``goalanchor`` as a native skill of its primary agent;
* optionally the MCP server in ``<DATA_DIR>/mcp.json``.

The plugin package declares the MCP server, so the server is registered once.
Merging it into ``<DATA_DIR>/mcp.json`` as well is opt-in: the host allocates a
separate runtime name per source, so both at once would expose the same tools
twice.  A plugin package may only launch a PATH-resolved executable, so the
package starts the interpreter by name while the hook command keeps the
absolute one.

The package is built in a staging directory and swapped into place, every
JSON file is written atomically with a ``.bak`` of the previous content, and
nothing is ever written through a symbolic link.

Two properties of the host shape the installer:

* the host matches a hook matcher as a list of exact alternatives and never
  as a regular expression, so the gate registers without a matcher and lets
  the gate itself decide which tool calls need a grant;
* the host reads every exit code other than 0 or 2 as a failure and lets the
  tool call through, so the launcher denies the call itself when it cannot
  start the gate.

The user scope never runs on the virtual environment of the checkout it was
installed from: that checkout can be moved or deleted, and a gate that cannot
start lets every mutating tool call through.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .._grants import HOST_ENV
from .._hosts.mcp_json import load_json, merge_servers, write_json
from . import paths as minimax_paths
from .hook import GATE_HOOK_NAME, GATE_MATCHER
from .paths import DEFAULT_AGENT_NAME, GRANT_HOST, PLUGIN_ID
from .plugin import (
    DARK_ICON_FILE,
    HOOK_LAUNCHER_FILE,
    HOOKS_FILE,
    ICON_FILE,
    MANIFEST_DIR,
    MANIFEST_FILE,
    MCP_FILE,
    SKILL_DIR,
    SKILL_FILE,
    path_interpreter,
    render_hook_launcher,
    render_hooks,
    render_icon,
    render_manifest,
    render_mcp_servers,
)

#: Hook timeout in seconds.  The runtime caps a handler at ten seconds and
#: shares one event budget, so the gate stays well inside both.
HOOK_TIMEOUT = 5

#: Name of the MCP server GoalAnchor registers.
MCP_SERVER_NAME = "goalanchor"


def source_root() -> Path:
    """Return the directory that has to be on ``sys.path`` to import GoalAnchor."""

    return Path(__file__).resolve().parents[2]


def import_root() -> Path | None:
    """Return the directory GoalAnchor can be imported from, if there is one.

    The checkout the installer runs from is preferred, because it is the code
    that is being installed.  A moved or deleted checkout falls back to the
    installed distribution, so the launcher and the MCP server keep working
    instead of pointing at a path that no longer exists.
    """

    root = source_root()
    if (root / "goalanchor" / "__init__.py").is_file():
        return root
    try:
        from importlib.metadata import distribution

        located = Path(str(distribution("goalanchor").locate_file("goalanchor")))
    except Exception:
        return None
    parent = located.parent
    if (parent / "goalanchor" / "__init__.py").is_file():
        return parent
    return None


def distribution_installed() -> bool:
    """Return whether GoalAnchor is installed as a distribution.

    A checkout is not a distribution: the gate survives a moved or deleted
    checkout only when GoalAnchor is installed as a package.
    """

    try:
        from importlib.metadata import distribution

        distribution("goalanchor")
    except Exception:
        return False
    return True


def python_executable(project_root: str | Path | None = None) -> str:
    """Return the interpreter that runs the GoalAnchor MCP server and gate."""

    base = Path(project_root).expanduser().resolve() if project_root is not None else source_root()
    candidates = (
        base / ".venv" / "Scripts" / "python.exe",
        base / ".venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def python_path_env(root: Path | None = None) -> dict[str, str]:
    """Return the environment the MCP server needs to import GoalAnchor."""

    base = root or import_root()
    if base is None:
        return {}
    existing = os.environ.get("PYTHONPATH", "")
    value = str(base) if not existing else str(base) + os.pathsep + existing
    # The MCP server has to know which host it serves: without it, a grant it
    # issues lands in the store of a host whose gate never reads it.
    return {"PYTHONPATH": value, HOST_ENV: GRANT_HOST}


def _hook_command(python: str, launcher: Path | None, enforcement: str) -> tuple[str, str]:
    """Return the ``(command, commandWindows)`` pair that runs the gate."""

    if launcher is not None:
        target = str(launcher).replace("\\", "/")
        command = f'"{python}" "{target}" --enforcement {enforcement}'
        return command, command
    command = f'"{python}" -m goalanchor._minimax_code.hook --enforcement {enforcement}'
    return command, command


def _scope_paths(
    scope: str,
    base: Path,
    root: Path | None,
    agent: str,
) -> tuple[Path, Path, Path]:
    """Return the ``(hooks file, mcp config, skill directory)`` of one scope."""

    if scope == "user":
        return (
            minimax_paths.user_hooks_path(base),
            minimax_paths.mcp_config_path(base),
            minimax_paths.agent_skills_root(base, agent) / PLUGIN_ID,
        )
    if root is None:
        raise ValueError("project scope requires project_root")
    return (
        minimax_paths.project_hooks_path(root),
        minimax_paths.mcp_config_path(base),
        minimax_paths.project_skills_root(root) / PLUGIN_ID,
    )


def _other_scope_hooks_file(
    scope: str,
    *,
    root: Path | None,
    home: str | Path | None,
    profile: str | None,
    data_dir: str | Path | None,
) -> Path | None:
    """Return the hook file of the scope that is not the one being installed.

    The host runs the handlers of both scope files for one event, so the
    installer has to know whether the other scope already registers the
    gate.
    """

    if scope == "user":
        return minimax_paths.project_hooks_path(root) if root is not None else None
    user_base = minimax_paths.data_dir(home, profile=profile, override=data_dir)
    return minimax_paths.user_hooks_path(user_base)


def _gate_group(*, command: str, command_windows: str) -> dict[str, Any]:
    """Return the hook group that registers the gate.

    The group carries no matcher.  The host matches a matcher as a list of
    exact alternatives and never as a regular expression, so a pattern like
    ``mcp__.+`` would never match and every ``mcp__<server>__<tool>`` call
    would bypass the gate.  Without a matcher the host runs the handler for
    every tool call, and the gate itself decides which of them need a grant.
    """

    handler: dict[str, Any] = {
        "type": "command",
        "name": GATE_HOOK_NAME,
        "command": command,
        "timeout": HOOK_TIMEOUT,
    }
    if command_windows:
        handler["commandWindows"] = command_windows
    return {"hooks": [handler]}


def _is_goalanchor_group(entry: Any) -> bool:
    if not isinstance(entry, Mapping):
        return False
    handlers = entry.get("hooks")
    if not isinstance(handlers, list):
        return False
    return any(isinstance(item, Mapping) and item.get("name") == GATE_HOOK_NAME for item in handlers)


def gate_registered(hooks_file: Path) -> bool:
    """Return whether the hook file already registers the GoalAnchor gate."""

    if not hooks_file.is_file():
        return False
    document = load_json(hooks_file)
    hooks = document.get("hooks") if isinstance(document, Mapping) else None
    groups = hooks.get("PreToolUse") if isinstance(hooks, Mapping) else None
    if not isinstance(groups, list):
        return False
    return any(_is_goalanchor_group(entry) for entry in groups)


def merge_user_hooks(current: Mapping[str, Any], group: Mapping[str, Any]) -> dict[str, Any]:
    """Return the user hook document with *group* as its only GoalAnchor entry.

    Unrelated top-level keys, other events and other groups of the same event
    are preserved verbatim; a previous GoalAnchor entry is replaced in place.
    """

    document = dict(current)
    document["enabled"] = True
    hooks = document.get("hooks")
    events = dict(hooks) if isinstance(hooks, Mapping) else {}
    groups = events.get("PreToolUse")
    entries = list(groups) if isinstance(groups, list) else []
    kept = [entry for entry in entries if not _is_goalanchor_group(entry)]
    kept.append(dict(group))
    events["PreToolUse"] = kept
    document["hooks"] = events
    return document


def _assert_writable(path: Path) -> None:
    """Refuse to write through a symbolic link."""

    if path.is_symlink():
        raise ValueError(
            f"refusing to write through the symlink {path}; "
            "point the installer at a directory GoalAnchor may own"
        )


def _install_tree(source: Path, target: Path) -> None:
    """Copy *source* to *target*, replacing whatever was there."""

    _assert_writable(target)
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)


def _swap_package(staging: Path, target: Path) -> None:
    """Replace *target* with *staging* in one rename pair."""

    _assert_writable(target)
    previous = target.with_name(target.name + ".previous")
    if previous.exists():
        shutil.rmtree(previous, ignore_errors=True)
    if target.exists():
        os.replace(target, previous)
    try:
        os.replace(staging, target)
    except OSError:
        if previous.exists():
            os.replace(previous, target)
        raise
    shutil.rmtree(previous, ignore_errors=True)


def _build_package(
    staging: Path,
    *,
    version: str,
    python: str,
    env: Mapping[str, str],
    skill_dir: Path,
    source_root_path: Path | None,
) -> None:
    """Write the whole MiniMax Plugin V1 package into *staging*."""

    staging.mkdir(parents=True, exist_ok=True)
    (staging / MANIFEST_DIR).mkdir(parents=True, exist_ok=True)
    write_json(staging / MANIFEST_DIR / MANIFEST_FILE, render_manifest(version=version), backup=False)
    write_json(
        staging / MCP_FILE,
        render_mcp_servers(command=path_interpreter(python), env=dict(env)),
        backup=False,
    )
    launcher = staging / HOOK_LAUNCHER_FILE
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(
        render_hook_launcher(source_root=source_root_path, version=version),
        encoding="utf-8",
        newline="\n",
    )
    plugin_command = f'"{python}" "${{PLUGIN_ROOT}}/{HOOK_LAUNCHER_FILE}"'
    write_json(
        staging / HOOKS_FILE,
        render_hooks(command=plugin_command, command_windows=plugin_command),
        backup=False,
    )
    shutil.copytree(skill_dir, staging / SKILL_DIR, dirs_exist_ok=True)
    (staging / ICON_FILE).write_bytes(render_icon())
    (staging / DARK_ICON_FILE).write_bytes(render_icon((96, 156, 240)))


def install(
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
    data_dir: str | Path | None = None,
    profile: str | None = None,
    agent: str = DEFAULT_AGENT_NAME,
    skill_source: str | Path | None = None,
    python: str | None = None,
    enforcement: str = "audit",
    with_plugin: bool = True,
    with_hooks: bool = True,
    with_skill: bool = True,
    with_user_mcp: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Install the GoalAnchor native integration into MiniMax Code."""

    if scope not in {"user", "project"}:
        raise ValueError("scope must be 'user' or 'project'")
    if enforcement not in {"audit", "enforce", "off"}:
        raise ValueError("enforcement must be 'audit', 'enforce' or 'off'")

    root = Path(project_root).expanduser().resolve() if project_root is not None else None
    if scope == "project" and root is None:
        raise ValueError("project scope requires project_root")

    if scope == "user":
        base = minimax_paths.data_dir(home, profile=profile, override=data_dir)
    else:
        assert root is not None
        base = minimax_paths.project_dir(root)

    # The plugin loader only scans <DATA_DIR>/plugins, so a project-scoped
    # package would never be loaded; the project scope only owns the hook
    # file and the project skill root.
    if scope != "user":
        with_plugin = False

    plugin_target = minimax_paths.plugin_dir(base)
    # The user scope gate must not depend on the plugin package: the host's
    # plugin manager may remove that directory while the user hook file stays.
    user_launcher = base / "goalanchor" / "hook.py"
    hooks_file, mcp_file, skill_target = _scope_paths(scope, base, root, agent)

    # The host runs the handlers of the user-scope and the project-scope hook
    # file for one event together, so a gate registered in both files would
    # consume the one-time grant in one handler and deny the operation in the
    # other one.
    other_hooks_file = _other_scope_hooks_file(
        scope, root=root, home=home, profile=profile, data_dir=data_dir
    )
    duplicate_message = ""
    if with_hooks and other_hooks_file is not None and gate_registered(other_hooks_file):
        duplicate_message = (
            f"the GoalAnchor gate is already registered in {other_hooks_file}; "
            "the host runs the handlers of the user-scope and the project-scope "
            "hook file for one event together, so a second gate would consume "
            "the one-time grant and deny the operation the first one approved. "
            "Uninstall that scope first."
        )
        if not dry_run:
            raise ValueError(duplicate_message)

    if python:
        interpreter = python
    elif scope == "project":
        interpreter = python_executable(root)
    else:
        # A user scope installation must not run on the virtual environment of
        # the checkout it was installed from: that checkout can be moved or
        # deleted, and a launcher that cannot start makes the host let every
        # mutating tool call through.
        interpreter = sys.executable
    env = python_path_env()
    skill_dir = _skill_source(skill_source)
    version = _version()
    # The launcher resolves the package from this root; when there is none,
    # the launcher falls back to the installed distribution.
    launcher_source_root = import_root()
    command, command_windows = _hook_command(
        interpreter, user_launcher if with_hooks else None, enforcement
    )
    # A plugin package may only launch a PATH-resolved executable, so the MCP
    # server inside the package starts the interpreter by name.
    mcp_command = path_interpreter(interpreter)

    plan: dict[str, Any] = {
        "host": "minimax-code",
        "scope": scope,
        "dry_run": dry_run,
        "data_dir": str(base),
        "plugin_dir": str(plugin_target),
        "hooks_file": str(hooks_file),
        "hook_launcher": str(user_launcher),
        "mcp_config": str(mcp_file),
        "skill_dir": str(skill_target),
        "grants_path": str(minimax_paths.grants_path(root)),
        "grant_stores_read": [str(path) for path in minimax_paths.candidate_grant_stores(root)],
        "audit_path": str(minimax_paths.audit_path(root)),
        "claims_path": str(minimax_paths.claims_path(root)),
        "python": interpreter,
        "mcp_command": mcp_command,
        "enforcement": enforcement,
        "gate_matcher": GATE_MATCHER,
        "written": [],
        "skipped": [],
        "warnings": [],
    }
    if with_plugin and shutil.which(mcp_command) is None:
        plan["warnings"].append(
            f"{mcp_command!r} does not resolve on PATH, so the MCP server declared by the "
            "plugin package cannot start; install with --no-plugin --user-mcp to register "
            "the server in the host MCP file instead, which accepts an absolute interpreter"
        )
    if with_hooks and not distribution_installed():
        plan["warnings"].append(
            f"GoalAnchor is not installed as a distribution, so the gate can only be "
            f"imported from the checkout at {source_root()}; install GoalAnchor as a "
            "package (pip install goalanchor) so the gate survives a moved or deleted "
            "checkout"
        )
    if duplicate_message:
        plan["warnings"].append(duplicate_message)
    if with_plugin:
        plan["written"].append(str(plugin_target))
    if with_hooks:
        plan["written"].append(str(hooks_file))
    if with_skill:
        plan["written"].append(str(skill_target))
    if with_user_mcp:
        plan["written"].append(str(mcp_file))
    if dry_run:
        return plan

    if with_plugin:
        staging = minimax_paths.plugins_dir(base) / f".{PLUGIN_ID}.staging"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        try:
            _build_package(
                staging,
                version=version,
                python=interpreter,
                env=env,
                skill_dir=skill_dir,
                source_root_path=import_root(),
            )
            _swap_package(staging, plugin_target)
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
    else:
        plan["skipped"].append("plugin package")

    if with_hooks:
        _assert_writable(hooks_file)
        user_launcher.parent.mkdir(parents=True, exist_ok=True)
        user_launcher.write_text(
            render_hook_launcher(source_root=launcher_source_root, version=version),
            encoding="utf-8",
            newline="\n",
        )
        plan["written"].append(str(user_launcher))
        current = load_json(hooks_file) if hooks_file.is_file() else {}
        document = merge_user_hooks(
            current, _gate_group(command=command, command_windows=command_windows)
        )
        if document != current:
            write_json(hooks_file, document, backup=True)
    else:
        plan["skipped"].append("PreToolUse gate")

    if with_skill:
        _install_tree(skill_dir, skill_target)
    else:
        plan["skipped"].append("agent skill")

    if with_user_mcp:
        _assert_writable(mcp_file)
        current = load_json(mcp_file) if mcp_file.is_file() else {}
        server = {
            "type": "stdio",
            "command": interpreter,
            "args": ["-m", "goalanchor.mcp_server"],
            "env": dict(env),
            "enabled": True,
        }
        merged = merge_servers(current, {MCP_SERVER_NAME: server})
        if merged != current:
            write_json(mcp_file, merged, backup=True)
        plan["mcp_servers"] = sorted(merged.get("mcpServers", {}))
    else:
        plan["skipped"].append("user scope MCP server")

    return plan


def _installed_enforcement(gate: Any) -> str | None:
    """Return the enforcement mode the registered gate runs with.

    The mode lives in the command the host runs, so it is read back from the
    hook document: a user who switched the gate to ``enforce`` needs to see
    that the switch took effect, and the host never reports the mode itself.
    """

    if not isinstance(gate, Mapping):
        return None
    handlers = gate.get("hooks")
    if not isinstance(handlers, list):
        return None
    for handler in handlers:
        if not isinstance(handler, Mapping) or handler.get("name") != GATE_HOOK_NAME:
            continue
        command = handler.get("command")
        if not isinstance(command, str):
            continue
        for mode in ("audit", "enforce", "off"):
            if f"--enforcement {mode}" in command:
                return mode
    return None

def verify(
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
    data_dir: str | Path | None = None,
    profile: str | None = None,
    agent: str = DEFAULT_AGENT_NAME,
) -> dict[str, Any]:
    """Report what of the GoalAnchor integration MiniMax Code currently has."""

    root = Path(project_root).expanduser().resolve() if project_root is not None else None
    if scope == "user":
        base = minimax_paths.data_dir(home, profile=profile, override=data_dir)
    else:
        if root is None:
            raise ValueError("project scope requires project_root")
        base = minimax_paths.project_dir(root)

    plugin = minimax_paths.plugin_dir(base)
    hooks_file, mcp_file, skill = _scope_paths(scope, base, root, agent)
    manifest = plugin / MANIFEST_DIR / MANIFEST_FILE

    document = load_json(hooks_file) if hooks_file.is_file() else {}
    hooks = document.get("hooks")
    groups = hooks.get("PreToolUse", []) if isinstance(hooks, dict) else []
    gate = next((entry for entry in groups if _is_goalanchor_group(entry)), None)
    installed_matcher = gate.get("matcher") if isinstance(gate, dict) else None
    other_hooks_file = _other_scope_hooks_file(
        scope, root=root, home=home, profile=profile, data_dir=data_dir
    )
    duplicate_file = (
        str(other_hooks_file)
        if other_hooks_file is not None and gate_registered(other_hooks_file)
        else None
    )
    mcp = load_json(mcp_file) if mcp_file.is_file() else {}
    servers = mcp.get("mcpServers")
    servers = servers if isinstance(servers, dict) else {}

    report: dict[str, Any] = {
        "host": "minimax-code",
        "scope": scope,
        "data_dir": str(base),
        "plugin_dir": str(plugin),
        "plugin_installed": plugin.is_dir(),
        "plugin_manifest": str(manifest),
        "plugin_manifest_present": manifest.is_file(),
        "plugin_skill_present": (plugin / SKILL_DIR / SKILL_FILE).is_file(),
        "plugin_hooks_present": (plugin / HOOKS_FILE).is_file(),
        "plugin_mcp_present": (plugin / MCP_FILE).is_file(),
        "plugin_icons_present": (plugin / ICON_FILE).is_file()
        and (plugin / DARK_ICON_FILE).is_file(),
        "hooks_file": str(hooks_file),
        "hooks_file_present": hooks_file.is_file(),
        "hooks_enabled": document.get("enabled") is True,
        "gate_registered": gate is not None,
        "gate_matcher": installed_matcher,
        # An installation that predates the current gate keeps its old
        # matcher, and the host would then route no MCP tool call to the
        # gate at all.  The drift has to be visible, so that an upgrade
        # prompts a re-install.
        "gate_matcher_stale": installed_matcher != GATE_MATCHER,
        # The host runs the handlers of both scope files for one event, so a
        # gate registered in both files denies every granted operation.
        "gate_duplicate": duplicate_file is not None,
        "gate_duplicate_file": duplicate_file,
        "enforcement": _installed_enforcement(gate),
        "skill_dir": str(skill),
        "skill_installed": (skill / SKILL_FILE).is_file(),
        "mcp_config": str(mcp_file),
        "mcp_registered": MCP_SERVER_NAME in servers,
        "mcp_servers": sorted(servers),
        "grants_path": str(minimax_paths.grants_path(root)),
        "grant_stores_read": [str(path) for path in minimax_paths.candidate_grant_stores(root)],
        "audit_path": str(minimax_paths.audit_path(root)),
        "claims_path": str(minimax_paths.claims_path(root)),
    }
    if manifest.is_file():
        report["manifest"] = load_json(manifest)
    report["ok"] = bool(
        report["plugin_installed"]
        and report["plugin_manifest_present"]
        and report["plugin_skill_present"]
        and report["gate_registered"]
        and report["skill_installed"]
        and not report["gate_matcher_stale"]
        and not report["gate_duplicate"]
    )
    return report


def uninstall(
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
    data_dir: str | Path | None = None,
    profile: str | None = None,
    agent: str = DEFAULT_AGENT_NAME,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove the GoalAnchor files this installer owns."""

    root = Path(project_root).expanduser().resolve() if project_root is not None else None
    if scope == "user":
        base = minimax_paths.data_dir(home, profile=profile, override=data_dir)
    else:
        if root is None:
            raise ValueError("project scope requires project_root")
        base = minimax_paths.project_dir(root)

    plugin = minimax_paths.plugin_dir(base)
    hooks_file, mcp_file, skill = _scope_paths(scope, base, root, agent)

    removed: list[str] = []
    kept: list[str] = []
    if plugin.is_dir() and not plugin.is_symlink():
        removed.append(str(plugin))
        if not dry_run:
            shutil.rmtree(plugin, ignore_errors=True)
    else:
        kept.append(str(plugin))
    user_launcher = base / "goalanchor" / "hook.py"
    if user_launcher.is_file() and not user_launcher.is_symlink():
        removed.append(str(user_launcher))
        if not dry_run:
            user_launcher.unlink()
            parent = user_launcher.parent
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
    else:
        kept.append(str(user_launcher))
    if skill.is_dir() and not skill.is_symlink():
        removed.append(str(skill))
        if not dry_run:
            shutil.rmtree(skill, ignore_errors=True)
    else:
        kept.append(str(skill))

    if hooks_file.is_file() and not hooks_file.is_symlink():
        document = load_json(hooks_file)
        hooks = document.get("hooks")
        if isinstance(hooks, dict):
            groups = hooks.get("PreToolUse")
            if isinstance(groups, list):
                kept_groups = [entry for entry in groups if not _is_goalanchor_group(entry)]
                if kept_groups:
                    hooks["PreToolUse"] = kept_groups
                else:
                    hooks.pop("PreToolUse", None)
            if not hooks:
                document.pop("hooks", None)
            if not dry_run:
                write_json(hooks_file, document, backup=True)
            removed.append(str(hooks_file))
    else:
        kept.append(str(hooks_file))

    if mcp_file.is_file() and not mcp_file.is_symlink():
        document = load_json(mcp_file)
        servers = document.get("mcpServers")
        if isinstance(servers, dict) and MCP_SERVER_NAME in servers:
            updated = dict(document)
            updated["mcpServers"] = {
                name: value for name, value in servers.items() if name != MCP_SERVER_NAME
            }
            if not dry_run:
                write_json(mcp_file, updated, backup=True)
            removed.append(str(mcp_file))

    other_hooks_file = _other_scope_hooks_file(
        scope, root=root, home=home, profile=profile, data_dir=data_dir
    )
    duplicate_file = (
        str(other_hooks_file)
        if other_hooks_file is not None and gate_registered(other_hooks_file)
        else None
    )

    return {
        "host": "minimax-code",
        "scope": scope,
        "dry_run": dry_run,
        "removed": removed,
        "kept": kept,
        # The other scope still registers the gate: the host would then run
        # two handlers for one event.
        "gate_duplicate_file": duplicate_file,
    }


def _skill_source(source: str | Path | None = None) -> Path:
    from ..compat import find_skill_source

    return find_skill_source(source)


def _version() -> str:
    from .._version import __version__

    return __version__
