"""Render the WorkBuddy plugin package GoalAnchor installs.

A WorkBuddy plugin is a *directory*.  Its manifest lives in
``.codebuddy-plugin/plugin.json`` and follows Agent Plugins 1.0.0, so the
manifest carries the ``$schema`` of that version and only the fields that
version defines.  The runtime additionally accepts ``.workbuddy-plugin`` and
the legacy ``.claude-plugin`` directory names.

The package this module writes is laid out the way the runtime reads it::

    <plugin>/.codebuddy-plugin/plugin.json   the manifest
    <plugin>/hooks/hooks.json                 the plugin's own hook commands
    <plugin>/mcp.json                         the Agent Plugins MCP declaration
    <plugin>/skills/goalanchor/SKILL.md       a copy of the portable skill
    <plugin>/scripts/goalanchor-hook.cmd      the PreToolUse gate launcher

Two hook declarations are produced from the same source.  ``hooks/hooks.json``
is the directory WorkBuddy scans for plugin hooks, and ``components.hooks`` in
the manifest carries the same events for the manifest hook loader.  The
manifest also points at ``hooks/hooks.json`` with the ``hooks`` key, which is
how the shipped WorkBuddy plugins declare their hook file.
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


def pythonpath(source_root: Path, project: Path) -> str:
    """Return the ``PYTHONPATH`` value that exposes the goalanchor package."""

    parts = [str(source_root)]
    if project.resolve() != source_root.resolve():
        parts.append(str(project))
    return os.pathsep.join(parts)


def hook_launcher(
    *,
    python: str,
    source_root: Path,
    project: Path,
    grants: Path,
    enforcement: str,
) -> str:
    """Return the body of the PreToolUse launcher script."""

    if _WINDOWS:
        return (
            "@echo off\n"
            "setlocal\n"
            f'set "PYTHONPATH={pythonpath(source_root, project)};%PYTHONPATH%"\n'
            f'set "GOALANCHOR_WORKBUDDY_ROOT={project}"\n'
            f'set "GOALANCHOR_WORKBUDDY_GRANTS={grants}"\n'
            f'"{python}" -m goalanchor._workbuddy.hook --enforcement {enforcement}\n'
        )
    return (
        "#!/bin/sh\n"
        f'export PYTHONPATH="{pythonpath(source_root, project)}:${{PYTHONPATH:-}}"\n'
        f'export GOALANCHOR_WORKBUDDY_ROOT="{project}"\n'
        f'export GOALANCHOR_WORKBUDDY_GRANTS="{grants}"\n'
        f'exec "{python}" -m goalanchor._workbuddy.hook --enforcement {enforcement}\n'
    )


def mcp_launcher(*, python: str, source_root: Path, project: Path) -> str:
    """Return the body of the MCP launcher script."""

    if _WINDOWS:
        return (
            "@echo off\n"
            "setlocal\n"
            f'set "PYTHONPATH={pythonpath(source_root, project)};%PYTHONPATH%"\n'
            f'"{python}" -m goalanchor.mcp_server\n'
        )
    return (
        "#!/bin/sh\n"
        f'export PYTHONPATH="{pythonpath(source_root, project)}:${{PYTHONPATH:-}}"\n'
        f'exec "{python}" -m goalanchor.mcp_server\n'
    )


def write_text(path: Path, body: str) -> None:
    """Write one text file with LF endings, creating the parent directory."""

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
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
    grants: Path,
    enforcement: str,
    matcher: str = DEFAULT_MATCHER,
    skill_source: Path | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """Write the whole plugin package and return what was written.

    The skill is copied into the plugin so that the package is self
    contained: WorkBuddy discovers ``<plugin>/skills/<name>/SKILL.md`` on its
    own, next to the user and project skill roots.
    """

    plugin_dir.mkdir(parents=True, exist_ok=True)
    hook_body = hook_launcher(
        python=python,
        source_root=source_root,
        project=project,
        grants=grants,
        enforcement=enforcement,
    )
    # The package deliberately carries no hook declaration: the gate runs from
    # ``settings.json``.  A second copy inside the package would deny a
    # granted operation once the host registers the plugin.
    manifest_value = manifest()

    write_json(plugin_dir / MANIFEST_DIR / MANIFEST_FILE, manifest_value)
    write_json(
        plugin_dir / MCP_FILE,
        mcp_config(
            "python",
            env={"PYTHONPATH": pythonpath(source_root, project)},
        ),
    )
    write_text(plugin_dir / "scripts" / hook_script_name(), hook_body)
    write_text(
        plugin_dir / "scripts" / mcp_script_name(),
        mcp_launcher(python=python, source_root=source_root, project=project),
    )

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
        "mcp": str(plugin_dir / MCP_FILE),
        "hook_script": str(plugin_dir / "scripts" / hook_script_name()),
        "mcp_script": str(plugin_dir / "scripts" / mcp_script_name()),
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
