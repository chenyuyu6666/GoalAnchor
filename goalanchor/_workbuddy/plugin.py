"""Render the WorkBuddy plugin package GoalAnchor installs.

A WorkBuddy plugin is a *directory*.  Its manifest lives in
``.codebuddy-plugin/plugin.json`` and follows Agent Plugins 1.0.0, so the
manifest carries the ``$schema`` of that version and only the fields that
version defines.  The runtime additionally accepts ``.workbuddy-plugin`` and
the legacy ``.claude-plugin`` directory names.

The package this module writes is laid out the way the runtime reads it::

    <plugin>/.codebuddy-plugin/plugin.json   the manifest
    <plugin>/mcp.json                         the Agent Plugins MCP declaration
    <plugin>/skills/goalanchor/SKILL.md       a copy of the portable skill

The package carries no hook declaration and no launcher.  The gate runs from
``settings.json`` and its launcher lives outside the package, in
``<config>/goalanchor``: the host's plugin manager may remove the package
while the user hook file stays, and a missing command makes the host block
*every* mutating tool call.  A second launcher inside the package would also
go stale on its own, because it would freeze the enforcement mode of the
install that wrote it.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .._version import __version__
from . import PLUGIN_NAME
from .paths import MARKER

#: Agent Plugins 1.0.0 manifest schema.
AGENT_PLUGINS_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"

#: Agent Plugins 1.0.0 MCP schema.
AGENT_PLUGINS_MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"

#: The directory the manifest lives in.
MANIFEST_DIR = ".codebuddy-plugin"

#: The manifest file name inside :data:`MANIFEST_DIR`.
MANIFEST_FILE = "plugin.json"

#: The plugin's own hook file, relative to the plugin directory.
HOOKS_FILE = "hooks/hooks.json"

#: The plugin's own MCP declaration, relative to the plugin directory.
MCP_FILE = "mcp.json"

#: The skill directory inside the plugin, relative to the plugin directory.
SKILL_DIR = "skills/goalanchor"

#: The default matcher.  It names every tool WorkBuddy itself treats as
#: mutating, plus MCP tool calls, so that a mutating MCP tool is gated too.
DEFAULT_MATCHER = "^(Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit|mcp__.+)$"

#: The matcher that mirrors WorkBuddy's own dangerous-tool set exactly.
HOST_MATCHER = "^(Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit)$"

DESCRIPTION = (
    "GoalAnchor's PreToolUse gate for WorkBuddy: a mutating tool call needs a "
    "one-time grant issued by goalanchor_preflight, and read-only tools are "
    "never blocked."
)

_WINDOWS = os.name == "nt"


def manifest(
    *,
    version: str = __version__,
    skills: Sequence[str] = (f"./{SKILL_DIR}",),
    hooks_file: str | None = None,
    components: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the ``.codebuddy-plugin/plugin.json`` object.

    The Agent Plugins 1.0.0 reader keeps ``$schema``, ``name``, ``version``,
    ``description``, ``author``, ``homepage``, ``repository``, ``license``,
    ``keywords`` and ``extensions``; anything else is reported as a
    non-standard field and ignored.  ``hooks``, ``skills`` and ``components``
    are WorkBuddy's own keys and are what the host reads.
    """

    manifest_value: dict[str, Any] = {
        "$schema": AGENT_PLUGINS_SCHEMA,
        "name": PLUGIN_NAME,
        "version": version,
        "description": DESCRIPTION,
        "author": {"name": "GoalAnchor"},
        "license": "MIT",
        "keywords": ["goalanchor", "governance", "pretooluse", "verification", "mcp"],
        "skills": list(skills),
    }
    if components:
        # The gate lives in ``settings.json`` only.  Declaring it in the package
        # as well would run it twice once the host registers the plugin: the
        # first hook consumes the one-time grant, the second finds none and
        # denies the very operation that was just authorised.
        manifest_value["components"] = {"hooks": dict(components)}
    if hooks_file:
        manifest_value["hooks"] = hooks_file
    return manifest_value


def hooks_config(
    command: str,
    *,
    matcher: str = DEFAULT_MATCHER,
    timeout: int = 30,
) -> dict[str, Any]:
    """Return the hook configuration for one command hook.

    The shape is the one WorkBuddy reads from ``settings.json`` and from a
    plugin's ``hooks/hooks.json``: one entry per event, each entry carrying a
    ``matcher`` regular expression and the list of hooks to run for it.
    """

    return {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": matcher,
                    "hooks": [
                        {
                            "type": "command",
                            "command": command,
                            "timeout": timeout,
                        }
                    ],
                }
            ]
        }
    }


def hook_events(config: Mapping[str, Any]) -> dict[str, Any]:
    """Return the event map of a hook configuration.

    ``hooks_config`` returns the file shape ``{"hooks": {"<event>": [...]}}``;
    this returns the inner event map.
    """

    events = config.get("hooks")
    return dict(events) if isinstance(events, Mapping) else {}


def mcp_config(
    command: str,
    *,
    env: Mapping[str, str] | None = None,
    cwd: str = "${PLUGIN_ROOT}",
    args: Sequence[str] = (),
) -> dict[str, Any]:
    """Return the Agent Plugins MCP declaration for the plugin.

    Agent Plugins 1.0.0 accepts exactly two top-level keys, ``$schema`` and
    ``mcpServers``, and a stdio server may only carry ``type``, ``command``,
    ``args``, ``env`` and ``cwd``.  The command has to be a single executable
    token unless it is relative to the plugin root.
    """

    return {
        "$schema": AGENT_PLUGINS_MCP_SCHEMA,
        "mcpServers": {
            PLUGIN_NAME: {
                "type": "stdio",
                "command": command,
                "args": list(args),
                "env": dict(env or {}),
                "cwd": cwd,
            }
        },
    }


def _script_name(stem: str) -> str:
    return f"{stem}.cmd" if _WINDOWS else f"{stem}.sh"


def hook_script_name() -> str:
    """Return the file name of the PreToolUse launcher."""

    return _script_name("goalanchor-workbuddy-hook")


def mcp_script_name() -> str:
    """Return the file name of the MCP launcher."""

    return _script_name("goalanchor-workbuddy-mcp")


def pythonpath(source_root: Path) -> str:
    """Return the ``PYTHONPATH`` value that exposes the goalanchor package.

    Only the source root goes on the path.  The install-time project used to
    go there as well, which froze the launcher's view of the workspace into
    the checkout it was installed from: a project that moved or was deleted
    left the launcher pointing at a stale package - or at nothing at all.
    """

    return str(source_root)


def hook_launcher(
    *,
    python: str,
    source_root: Path,
    project: Path,
    enforcement: str,
) -> str:
    """Return the body of the PreToolUse launcher script.

    The launcher pins the enforcement mode and nothing else about the
    workspace.  The project root and the grant store are resolved by the hook
    itself from the ``cwd`` of the event, because the store the MCP server
    writes to is the one below the project the session runs in.  A launcher
    that pinned the install-time project would make every later session read
    a store the grants are never written to.
    """

    if _WINDOWS:
        return (
            "@echo off\n"
            "setlocal\n"
            f'set "PYTHONPATH={pythonpath(source_root)};%PYTHONPATH%"\n'
            f'"{python}" -m goalanchor._workbuddy.hook --enforcement {enforcement}\n'
        )
    return (
        "#!/bin/sh\n"
        f'export PYTHONPATH="{pythonpath(source_root)}:${{PYTHONPATH:-}}"\n'
        f'exec "{python}" -m goalanchor._workbuddy.hook --enforcement {enforcement}\n'
    )


def mcp_launcher(*, python: str, source_root: Path, project: Path) -> str:
    """Return the body of the MCP launcher script."""

    if _WINDOWS:
        return (
            "@echo off\n"
            "setlocal\n"
            f'set "PYTHONPATH={pythonpath(source_root)};%PYTHONPATH%"\n'
            f'"{python}" -m goalanchor.mcp_server\n'
        )
    return (
        "#!/bin/sh\n"
        f'export PYTHONPATH="{pythonpath(source_root)}:${{PYTHONPATH:-}}"\n'
        f'exec "{python}" -m goalanchor.mcp_server\n'
    )


def write_text(path: Path, body: str) -> None:
    """Write one text file atomically, keeping a ``.bak`` of the old file.

    The launcher is rewritten on every install, and the host may read it
    while it is being written: a half-written command makes the host block
    *every* mutating tool call.  The temporary file plus ``os.replace``
    makes the swap atomic, and the backup is the way back to the last
    working launcher.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    payload = body.replace("\r\n", "\n")
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(payload, encoding="utf-8", newline="\n")
    os.replace(temporary, path)
    if not _WINDOWS:
        try:
            path.chmod(0o755)
        except OSError:
            pass


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    """Write one JSON object, sorted and newline terminated."""

    write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def write_plugin(
    plugin_dir: Path,
    *,
    python: str,
    source_root: Path,
    project: Path,
    matcher: str = DEFAULT_MATCHER,
    skill_source: Path | None = None,
) -> dict[str, Any]:
    """Write the whole plugin package and return what was written.

    The skill is copied into the plugin so that the package is self
    contained: WorkBuddy discovers ``<plugin>/skills/<name>/SKILL.md`` on its
    own, next to the user and project skill roots.
    """

    plugin_dir.mkdir(parents=True, exist_ok=True)
    # The package deliberately carries no hook declaration, no launcher and
    # no MCP declaration: the gate runs from ``settings.json`` through a
    # launcher that lives outside the package, and the MCP server is
    # registered in the host's own MCP configuration.  A second copy inside
    # the package would deny a granted operation once the host registers
    # the plugin, and it would go stale as soon as the enforcement mode
    # changed.  A package MCP declaration is worse than none: it names the
    # bare interpreter without the module argument, so the server would
    # never start, and it pins the server to the package directory, where
    # the gate does not look for the grant store.
    for legacy in ("scripts", "hooks", ".claude-plugin"):
        stale = plugin_dir / legacy
        if stale.is_dir():
            shutil.rmtree(stale, ignore_errors=True)

    manifest_value = manifest()

    write_json(plugin_dir / MANIFEST_DIR / MANIFEST_FILE, manifest_value)

    skill_target = plugin_dir / SKILL_DIR
    copied = False
    if skill_source is not None and skill_source.is_dir():
        if skill_target.exists():
            shutil.rmtree(skill_target)
        shutil.copytree(skill_source, skill_target)
        copied = True

    return {
        "plugin_dir": str(plugin_dir),
        "manifest": str(plugin_dir / MANIFEST_DIR / MANIFEST_FILE),
        "hooks": None,
        "mcp": None,
        "skill": str(skill_target) if copied else None,
        "skill_copied": copied,
        "matcher": matcher,
        "marker": MARKER,
    }


__all__ = [
    "AGENT_PLUGINS_MCP_SCHEMA",
    "AGENT_PLUGINS_SCHEMA",
    "DEFAULT_MATCHER",
    "HOOKS_FILE",
    "HOST_MATCHER",
    "MANIFEST_DIR",
    "MANIFEST_FILE",
    "MCP_FILE",
    "SKILL_DIR",
    "hook_events",
    "hook_launcher",
    "hook_script_name",
    "hooks_config",
    "manifest",
    "mcp_config",
    "mcp_launcher",
    "mcp_script_name",
    "pythonpath",
    "write_json",
    "write_plugin",
    "write_text",
]
