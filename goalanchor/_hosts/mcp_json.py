"""Merge the GoalAnchor MCP server into a host's ``mcp.json`` file.

WorkBuddy (``~/.workbuddy/mcp.json``) and MiniMax Code (``~/.minimax/mcp.json``)
both read the ``mcpServers`` object shape, so one writer covers both hosts.
Only GoalAnchor's own entry is written: every other entry the user configured
(for example ``magpie`` or ``node_repl``) is preserved verbatim.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .._grants import HOST_ENV

SERVER_NAME = "goalanchor"
SERVER_ARGS: tuple[str, ...] = ("-m", "goalanchor.mcp_server")


def load_json(path: Path) -> dict[str, Any]:
    """Read one JSON object, treating a missing file as an empty config."""

    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def write_json(path: Path, value: Mapping[str, Any], *, backup: bool = True) -> None:
    """Write one JSON object atomically, keeping a ``.bak`` of the old file."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def merge_servers(
    current: Mapping[str, Any], servers: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Merge *servers* into ``mcpServers``, keeping the user's other entries."""

    merged = dict(current)
    existing = merged.get("mcpServers")
    if existing is None:
        existing = {}
    if not isinstance(existing, dict):
        raise ValueError("mcpServers must be a JSON object")
    updated = dict(existing)
    for name, entry in servers.items():
        if not isinstance(name, str) or not name:
            raise ValueError("MCP server names must be non-empty strings")
        if not isinstance(entry, Mapping):
            raise ValueError(f"MCP server {name} must be an object")
        updated[name] = dict(entry)
    merged["mcpServers"] = updated
    return merged


def server_entry(*, python: str = "python", env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return the stdio declaration for the GoalAnchor MCP server."""

    return {
        "type": "stdio",
        "command": python,
        "args": list(SERVER_ARGS),
        "env": dict(env or {}),
    }


def register_mcp_json(
    path: Path,
    *,
    python: str = "python",
    host: str | None = None,
    backup: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Register the GoalAnchor MCP server in one ``mcp.json`` file.

    *host* names the host the server serves.  The MCP server writes its
    grants into that host's store, so it has to be told which one it is: a
    grant issued for one host is never consumed by another.
    """

    current = load_json(path)
    env = {HOST_ENV: host} if host else None
    merged = merge_servers(current, {SERVER_NAME: server_entry(python=python, env=env)})
    servers = merged["mcpServers"]
    changed = merged != current
    if changed and not dry_run:
        write_json(path, merged, backup=backup)
    return {
        "config_path": str(path),
        "server": SERVER_NAME,
        "changed": changed,
        "dry_run": dry_run,
        "servers": sorted(servers),
        "preserved_servers": sorted(name for name in servers if name != SERVER_NAME),
    }
