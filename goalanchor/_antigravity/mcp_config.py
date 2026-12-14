"""Read, merge, and atomically write Antigravity MCP configuration."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def write_json(path: Path, value: Mapping[str, Any], *, backup: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        backup_path = path.with_name(path.name + ".bak")
        shutil.copy2(path, backup_path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def merge_servers(
    current: Mapping[str, Any], servers: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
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


def remove_servers(current: Mapping[str, Any], names: set[str]) -> tuple[dict[str, Any], list[str]]:
    merged = dict(current)
    existing = merged.get("mcpServers")
    if not isinstance(existing, dict):
        return merged, []
    updated = dict(existing)
    removed = [name for name in sorted(names) if name in updated]
    for name in removed:
        del updated[name]
    merged["mcpServers"] = updated
    return merged, removed
