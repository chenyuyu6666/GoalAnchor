"""Merge the GoalAnchor MCP server and Skill root into StepCode's ``config.toml``.

StepCode discovers both Skills and MCP servers only through
``~/.stepcode/config.toml``: the top-level ``skills`` array lists local skill
roots (a directory that holds ``<name>/SKILL.md`` folders, the same convention
its plugin manifests use) and the ``mcp_servers`` table declares one sub-table
per server.  Both are merged into the existing document, so unrelated keys,
tables and comments survive untouched and only GoalAnchor's own entries are
written.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .._grants import HOST_ENV

SERVER_NAME = "goalanchor"
SERVER_ARGS: tuple[str, ...] = ("-m", "goalanchor.mcp_server")

_TABLE_HEADER = re.compile(r"^\s*\[([^\[\]]+)\]\s*$")
_ARRAY_TABLE_HEADER = re.compile(r"^\s*\[\[([^\[\]]+)\]\]\s*$")
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


class _Table:
    """One ``[header]`` block with the lines that follow it."""

    def __init__(self, header: str, kind: str, body: list[str]) -> None:
        self.header = header
        self.kind = kind
        self.body = body


def _render_string(value: str) -> str:
    # JSON string escaping is a subset of TOML basic strings, so the same
    # encoder produces valid TOML for Windows paths and Unicode text.
    return json.dumps(value, ensure_ascii=False)


def _render_key(key: str) -> str:
    return key if _BARE_KEY.match(key) else _render_string(key)


def _render_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _render_string(value)
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, Sequence):
        return "[" + ", ".join(_render_value(item) for item in value) + "]"
    if isinstance(value, Mapping):
        body = ", ".join(
            f"{_render_key(str(key))} = {_render_value(item)}" for key, item in value.items()
        )
        return "{ " + body + " }"
    raise ValueError(f"unsupported TOML value: {value!r}")


def _split_key_path(raw: str) -> list[str]:
    """Split a dotted table path, honouring quoted key parts."""

    parts: list[str] = []
    current = ""
    quote = ""
    for char in raw:
        if quote:
            if char == quote:
                quote = ""
            else:
                current += char
            continue
        if char in "\"'":
            quote = char
            continue
        if char == ".":
            parts.append(current.strip())
            current = ""
            continue
        current += char
    parts.append(current.strip())
    return parts


def _parse_document(text: str) -> tuple[list[str], list[_Table]]:
    """Split a TOML document into its preamble and its table blocks."""

    preamble: list[str] = []
    tables: list[_Table] = []
    for line in text.splitlines():
        if _ARRAY_TABLE_HEADER.match(line):
            tables.append(_Table(line, "array", []))
            continue
        if _TABLE_HEADER.match(line):
            tables.append(_Table(line, "table", []))
            continue
        if tables:
            tables[-1].body.append(line)
        else:
            preamble.append(line)
    return preamble, tables


def _join_document(preamble: list[str], tables: list[_Table], *, trailing_newline: bool) -> str:
    lines = list(preamble)
    for table in tables:
        lines.append(table.header)
        lines.extend(table.body)
    text = "\n".join(lines)
    if trailing_newline and text and not text.endswith("\n"):
        text += "\n"
    return text


def _assignment_span(lines: list[str], start: int) -> int:
    """Return the index just past the logical expression starting at *start*."""

    depth = 0
    quote = ""
    escaped = False
    for index in range(start, len(lines)):
        for char in lines[index]:
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = ""
                continue
            if char in "\"'":
                quote = char
                continue
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
        if depth == 0 and not quote:
            return index + 1
    return len(lines)


def _find_assignment(lines: list[str], key: str) -> int | None:
    """Return the index of a top-level ``key =`` assignment, if present."""

    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for index, line in enumerate(lines):
        if pattern.match(line):
            return index
    return None


def _remove_assignment(lines: list[str], key: str) -> list[str]:
    """Drop a ``key =`` assignment (and any continuation lines) from *lines*."""

    index = _find_assignment(lines, key)
    if index is None:
        return lines
    end = _assignment_span(lines, index)
    return lines[:index] + lines[end:]


def _render_block(path: Sequence[str], entry: Mapping[str, Any]) -> list[str]:
    header = "[" + ".".join(_render_key(part) for part in path) + "]"
    body = [f"{_render_key(str(key))} = {_render_value(value)}" for key, value in entry.items()]
    return [header, *body]


def merge_mcp_server(text: str, name: str, entry: Mapping[str, Any]) -> str:
    """Merge one MCP server declaration into ``mcp_servers``.

    The server is written as its own ``[mcp_servers.<name>]`` table.  An
    existing table of that name is replaced, an inline key inside an existing
    ``[mcp_servers]`` table is removed first (a table and a key of the same
    name would be a duplicate definition), and a missing table is appended.
    """

    preamble, tables = _parse_document(text)
    if _find_assignment(preamble, "mcp_servers") is not None:
        raise ValueError(
            "config.toml declares mcp_servers inline; convert it to a "
            "[mcp_servers] table before registering the GoalAnchor server"
        )
    target = ["mcp_servers", name]
    block = _render_block(target, entry)

    for table in tables:
        if table.kind == "table" and _split_key_path(table.header[1:-1]) == target:
            # Keep the blank line that separated the table from the next one.
            separated = bool(table.body) and not table.body[-1].strip()
            table.body = block[1:]
            if separated:
                table.body.append("")
            return _join_document(preamble, tables, trailing_newline=text.endswith("\n"))

    for table in tables:
        if table.kind != "table" or _split_key_path(table.header[1:-1]) != ["mcp_servers"]:
            continue
        table.body = _remove_assignment(table.body, name)
        if table.body and table.body[-1].strip():
            table.body.append("")
        table.body.extend(block)
        return _join_document(preamble, tables, trailing_newline=text.endswith("\n"))

    if tables and tables[-1].body and tables[-1].body[-1].strip():
        tables[-1].body.append("")
    tables.append(_Table(block[0], "table", block[1:]))
    return _join_document(preamble, tables, trailing_newline=text.endswith("\n"))


def merge_skills(text: str, paths: Sequence[str]) -> tuple[str, list[str]]:
    """Add *paths* to the top-level ``skills`` array.

    Returns the merged document and the resulting array.  The older object
    form (``[skills]`` with ``customDirectories``) is migrated the way StepCode
    migrates it on load: the directories become the array and
    ``enableSkillCommands`` is promoted to the top level.
    """

    document = tomllib.loads(text) if text.strip() else {}
    existing = document.get("skills")
    values: list[str] = []
    enable_skill_commands: bool | None = None
    if isinstance(existing, Mapping):
        directories = existing.get("customDirectories")
        if isinstance(directories, list):
            values = [item for item in directories if isinstance(item, str)]
        flag = existing.get("enableSkillCommands")
        if isinstance(flag, bool):
            enable_skill_commands = flag
    elif isinstance(existing, list):
        values = [item for item in existing if isinstance(item, str)]
    for path in paths:
        if path not in values:
            values.append(path)

    preamble, tables = _parse_document(text)
    tables = [
        table
        for table in tables
        if not (table.kind == "table" and _split_key_path(table.header[1:-1]) == ["skills"])
    ]
    rendered = f"skills = {_render_value(values)}"
    index = _find_assignment(preamble, "skills")
    if index is None:
        # Top-level keys must precede the first table header.
        preamble.append(rendered)
    else:
        end = _assignment_span(preamble, index)
        preamble[index:end] = [rendered]
    if enable_skill_commands is not None and _find_assignment(preamble, "enableSkillCommands") is None:
        preamble.append(f"enableSkillCommands = {'true' if enable_skill_commands else 'false'}")
    return _join_document(preamble, tables, trailing_newline=text.endswith("\n")), values


def write_text(path: Path, text: str, *, backup: bool = True) -> None:
    """Write one TOML document atomically, keeping a ``.bak`` of the old file."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def register_stepcode(
    path: Path,
    *,
    python: str = "python",
    skill_root: str | Path | None = None,
    backup: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Register the GoalAnchor MCP server (and Skill root) in ``config.toml``."""

    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text.strip():
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{path} is not valid TOML: {exc}") from exc
    document = tomllib.loads(text) if text.strip() else {}
    servers = document.get("mcp_servers")
    if servers is not None and not isinstance(servers, Mapping):
        raise ValueError(f"{path} declares mcp_servers as a non-table value")

    merged = merge_mcp_server(
        text,
        SERVER_NAME,
        {
            "command": python,
            "args": list(SERVER_ARGS),
            # The MCP server has to know which host it serves: without it, a
            # grant it issues lands in the store of a host whose gate never
            # reads it.
            "env": {HOST_ENV: "stepcode"},
        },
    )
    registered_skills: list[str] = []
    if skill_root is not None:
        merged, registered_skills = merge_skills(merged, [str(skill_root)])
    try:
        tomllib.loads(merged)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} would become invalid TOML: {exc}") from exc

    changed = merged != text
    if changed and not dry_run:
        write_text(path, merged, backup=backup)
    preserved = sorted(
        name for name in (servers or {}) if isinstance(name, str) and name != SERVER_NAME
    )
    return {
        "config_path": str(path),
        "server": SERVER_NAME,
        "changed": changed,
        "dry_run": dry_run,
        "servers": sorted([*(servers or {}), SERVER_NAME]),
        "preserved_servers": preserved,
        "skill_root": str(skill_root) if skill_root is not None else None,
        "registered_skills": registered_skills,
    }
