"""Filesystem paths for the Antigravity integration."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import PLUGIN_NAME

USER_CONFIG_DIR = (".gemini", "config")
PLUGIN_DIR = "plugins"
PROJECT_PLUGIN_DIR = (".agents", "plugins")
GRANTS_DIR = (".goalanchor", "antigravity")


def project_root(start: str | Path | None = None) -> Path:
    """Return the nearest project root, falling back to *start*."""

    base = Path(start or Path.cwd()).resolve()
    if base.is_file():
        base = base.parent
    for candidate in (base, *base.parents):
        if (candidate / ".git").exists() or (candidate / "pyproject.toml").exists():
            return candidate
    return base


def user_config_root(home: str | Path | None = None) -> Path:
    return Path(home or Path.home()).expanduser() / USER_CONFIG_DIR[0] / USER_CONFIG_DIR[1]


def plugin_root(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> Path:
    if scope == "project":
        return project_root(project) / PROJECT_PLUGIN_DIR[0] / PROJECT_PLUGIN_DIR[1] / PLUGIN_NAME
    if scope == "user":
        return user_config_root(home) / PLUGIN_DIR / PLUGIN_NAME
    raise ValueError("scope must be 'project' or 'user'")


def workspace_plugin_root(workspace: str | Path) -> Path:
    """Return the plugin path directly under *workspace* without walking up.

    The IDE may open an outer directory while the Git/Python repository lives in
    a nested directory.  ``project_root`` intentionally searches upward for
    ``.git``/``pyproject.toml``; that is wrong for the IDE's workspace root, so
    this helper keeps the caller's path exactly.
    """

    base = Path(workspace).expanduser().resolve()
    return base / PROJECT_PLUGIN_DIR[0] / PROJECT_PLUGIN_DIR[1] / PLUGIN_NAME


def mcp_config_path(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> Path:
    if scope == "project":
        return plugin_root(scope, project=project, home=home) / "mcp_config.json"
    return user_config_root(home) / "mcp_config.json"


def grants_path(root: str | Path | None = None) -> Path:
    return project_root(root) / GRANTS_DIR[0] / GRANTS_DIR[1] / "grants.sqlite3"


def audit_path(root: str | Path | None = None) -> Path:
    return project_root(root) / GRANTS_DIR[0] / GRANTS_DIR[1] / "audit.jsonl"


def graphify_out_dir(
    root: str | Path | None = None,
    override: str | Path | None = None,
) -> Path:
    """Return the Graphify output directory.

    ``override`` wins, then Graphify's own ``GRAPHIFY_OUT`` environment
    variable, then ``<repo>/graphify-out``.  Relative values resolve against
    the project root.
    """

    base = project_root(root)
    raw = override if override is not None else os.environ.get("GRAPHIFY_OUT")
    if raw is not None and str(raw).strip():
        path = Path(str(raw).strip()).expanduser()
        if not path.is_absolute():
            path = base / path
        return path.resolve()
    return base / "graphify-out"


def graph_json(
    root: str | Path | None = None,
    override: str | Path | None = None,
) -> Path:
    return graphify_out_dir(root, override) / "graph.json"


def python_executable(root: str | Path | None = None) -> str:
    base = project_root(root)
    candidates = (
        base / ".venv" / "Scripts" / "python.exe",
        base / ".venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def uv_executable() -> str:
    found = shutil.which("uv") or shutil.which("uv.exe")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "uv.exe"
    return str(fallback) if fallback.is_file() else "uv"


def graphify_executable() -> str:
    return shutil.which("graphify") or shutil.which("graphify.exe") or "graphify"


def agy_executable() -> str:
    found = shutil.which("agy") or shutil.which("agy.exe")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        fallback = Path(local) / "magpie-agy-cli" / "agy.exe"
        if fallback.is_file():
            return str(fallback)
    return "agy"
