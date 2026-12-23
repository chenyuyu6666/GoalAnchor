"""Filesystem paths for the MiniMax Code integration.

MiniMax Code keeps everything under one data root: ``%USERPROFILE%\\.minimax``
by default.  ``MINIMAX_DATA_DIR`` and ``MAVIS_DATA_DIR`` override it, and a
profile lives next to the root as ``<DATA_DIR>-<profile>`` so two profiles can
share one installation.

The layout the runtime actually reads (verified in
``@mavis/local-runtime-v2/dist/service/skill/registry/roots.js`` and
``dist/service/hook-config/hook-config-files.js``):

.. code-block:: text

    <DATA_DIR>/
      hooks.json                              user scope hook file ("enabled": true)
      mcp.json                                configured MCP servers
      skills/<name>/SKILL.md                  user-global skill root
      agents/<agent>/skills/<name>/SKILL.md   agent-user skill root (priority 100)
      plugins/<plugin>/                       MiniMax Plugin V1 package
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from .._grants import host_store_path

CONFIG_DIR_NAME = ".minimax"
PLUGIN_ID = "goalanchor"
PLUGIN_NAME = "goalanchor"

#: Environment variables that override the data root, in priority order.
DATA_DIR_ENV: tuple[str, ...] = ("MINIMAX_DATA_DIR", "MAVIS_DATA_DIR")

#: The agent whose ``agent-user`` skill root has the highest priority.
DEFAULT_AGENT_NAME = "mavis"

#: Key of this host inside :data:`goalanchor._grants.GRANT_STORE_DIRS`.
GRANT_HOST = "minimax"


def data_dir(
    home: str | Path | None = None,
    *,
    profile: str | None = None,
    environ: Mapping[str, str] | None = None,
    override: str | Path | None = None,
) -> Path:
    """Return the MiniMax Code data root.

    ``override`` wins, then ``MINIMAX_DATA_DIR`` / ``MAVIS_DATA_DIR``, then
    ``<home>/.minimax``.  A ``profile`` is a sibling directory named
    ``<DATA_DIR>-<profile>``.
    """

    if override is not None:
        base = Path(override).expanduser()
    else:
        env = dict(os.environ if environ is None else environ)
        configured: str | None = None
        for name in DATA_DIR_ENV:
            value = env.get(name, "").strip()
            if value:
                configured = value
                break
        if configured is not None:
            base = Path(configured).expanduser()
        else:
            root = Path(home).expanduser() if home is not None else Path.home()
            base = root / CONFIG_DIR_NAME
    name = (profile or "").strip()
    if name:
        base = base.with_name(f"{base.name}-{name}")
    return base


def plugins_dir(data: str | Path) -> Path:
    """Return the directory the plugin loader scans."""

    return Path(data) / "plugins"


def plugin_dir(data: str | Path) -> Path:
    """Return the installed GoalAnchor plugin package directory."""

    return plugins_dir(data) / PLUGIN_ID


def user_skills_root(data: str | Path) -> Path:
    """Return the user-global skill root."""

    return Path(data) / "skills"


def agent_skills_root(data: str | Path, agent: str = DEFAULT_AGENT_NAME) -> Path:
    """Return the ``agent-user`` skill root of one agent."""

    return Path(data) / "agents" / agent / "skills"


def user_hooks_path(data: str | Path) -> Path:
    """Return the user-scope hook file."""

    return Path(data) / "hooks.json"


def mcp_config_path(data: str | Path) -> Path:
    """Return the configured MCP server file."""

    return Path(data) / "mcp.json"


def project_dir(project_root: str | Path) -> Path:
    """Return the project-scoped MiniMax Code directory."""

    return Path(project_root).expanduser().resolve() / CONFIG_DIR_NAME


def project_hooks_path(project_root: str | Path) -> Path:
    """Return the project-scope hook file."""

    return project_dir(project_root) / "hooks.json"


def project_skills_root(project_root: str | Path) -> Path:
    """Return the project-scoped skill root."""

    return project_dir(project_root) / "skills"


def goalanchor_dir(project_root: str | Path | None = None) -> Path:
    """Return the GoalAnchor state directory of one project."""

    base = Path(project_root).expanduser().resolve() if project_root is not None else Path.cwd()
    return base / ".goalanchor" / GRANT_HOST


def grants_path(project_root: str | Path | None = None) -> Path:
    """Return the per-project grant store of this host."""

    return host_store_path(GRANT_HOST, project_root=project_root)


def home_grants_path(home: str | Path | None = None) -> Path:
    """Return the grant store the host's own MCP server writes.

    MiniMax Code launches a stdio MCP server with the user's home directory as
    its working directory (``@mavis/mcp/dist/runtime/transport/stdio.js``:
    ``cwd: config.cwd ?? homedir()``) and the MCP server entry format has no
    ``cwd`` field.  ``goalanchor_preflight`` derives the grant store from that
    working directory, so the gate has to look there as well.
    """

    base = Path(home).expanduser() if home is not None else Path.home()
    return host_store_path(GRANT_HOST, project_root=base)


def candidate_grant_stores(project_root: str | Path | None = None) -> list[Path]:
    """Return the grant stores the gate may read, most specific first.

    The grant is written by the MCP server, whose working directory the gate
    cannot see.  Two anchors are plausible and cheap to check: the project
    the session runs in and the user's home directory - MiniMax Code
    launches a stdio MCP server with the home directory as its working
    directory.

    Only stores that already exist are returned.  The gate never creates one:
    the MCP server that issues the grants creates the store, and a store that
    does not exist cannot hold a grant.
    """

    candidates = (grants_path(project_root), home_grants_path())
    stores: list[Path] = []
    for candidate in candidates:
        if candidate not in stores and candidate.is_file():
            stores.append(candidate)
    return stores


def audit_path(project_root: str | Path | None = None) -> Path:
    """Return the audit log this host's gate appends to."""

    return goalanchor_dir(project_root) / "audit.jsonl"


def claims_path(project_root: str | Path | None = None) -> Path:
    """Return the file that records which tool call consumed which grant.

    The host runs the handlers of the user-scope and the project-scope hook
    file for one event together, so the same tool call reaches the gate
    twice.  The first handler consumes the one-time grant, and the second
    one finds none left; the claim tells the second handler that the call
    has already been authorised.
    """

    return goalanchor_dir(project_root) / "claims.jsonl"
