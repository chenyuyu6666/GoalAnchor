"""StepCode host paths.

StepCode keeps its user configuration in ``~/.stepcode``: the agent directory
holds extensions, agent profiles and prompts, while ``plugins/<id>`` holds
installed plugin packages.  Project scope uses ``<project>/.stepcode``.
"""

from __future__ import annotations

import os
from pathlib import Path

CONFIG_DIR_NAME = ".stepcode"

#: Key of this host inside :data:`goalanchor._grants.GRANT_STORE_DIRS`.
GRANT_HOST = "stepcode"
AGENT_DIR_NAME = "agent"
PLUGIN_ID = "goalanchor"
EXTENSION_FILE = "goalanchor-guard.mjs"

_ENV_ROOTS = ("STEPCODE_CONFIG_DIR", "STEPCODE_HOME")


def config_root(home: str | Path | None = None) -> Path:
    """Return the StepCode configuration root."""

    for name in _ENV_ROOTS:
        value = os.environ.get(name, "").strip()
        if value:
            return Path(value).expanduser()
    base = Path(home).expanduser() if home is not None else Path.home()
    return base / CONFIG_DIR_NAME


def agent_dir(home: str | Path | None = None) -> Path:
    """Return the StepCode agent directory (``<config>/agent``)."""

    return config_root(home) / AGENT_DIR_NAME


def extensions_dir(home: str | Path | None = None) -> Path:
    """Return the directory StepCode loads user extensions from."""

    return agent_dir(home) / "extensions"


def extension_path(home: str | Path | None = None) -> Path:
    """Return the path of the GoalAnchor guard extension."""

    return extensions_dir(home) / EXTENSION_FILE


def agents_dir(home: str | Path | None = None) -> Path:
    """Return the directory holding StepCode subagent profiles."""

    return agent_dir(home) / "agents"


def plugin_dir(home: str | Path | None = None) -> Path:
    """Return the installed GoalAnchor plugin package directory."""

    return config_root(home) / "plugins" / PLUGIN_ID


def skills_root(home: str | Path | None = None) -> Path:
    """Return the user skills root StepCode scans."""

    return config_root(home) / "skills"


def project_root_of(project_root: str | Path) -> Path:
    """Return the project StepCode directory for *project_root*."""

    return Path(project_root).expanduser().resolve() / CONFIG_DIR_NAME


def project_skills_root(project_root: str | Path) -> Path:
    """Return the project skills root StepCode scans."""

    return project_root_of(project_root) / "skills"


def project_extensions_dir(project_root: str | Path) -> Path:
    """Return the project extensions directory StepCode loads from."""

    return project_root_of(project_root) / "extensions"


def project_agents_dir(project_root: str | Path) -> Path:
    """Return the project subagent profile directory."""

    return project_root_of(project_root) / "agents"


def grants_path(project_root: str | Path | None = None) -> Path:
    """Return the cross-process grant store of one project.

    The guard extension does not pin a store: it resolves the store at
    runtime from the working directory of the host, which is where the MCP
    server that issues the grants runs in as well.  This helper is the
    per-project path the installer reports, and it resolves the store the
    same way the shared store does, so the report names the file the guard
    actually reads.
    """

    from .._grants import host_store_path

    return host_store_path(GRANT_HOST, project_root=project_root)


def candidate_grant_stores() -> list[Path]:
    """Return the grant stores the guard may read, most specific first.

    The grant is written by the MCP server, whose working directory the guard
    cannot see.  Two anchors are plausible and cheap to check: the working
    directory of the host process - where the MCP server starts unless its
    entry names another directory - and the user's home directory.

    Only stores that already exist are returned.  The guard never creates
    one: the MCP server that issues the grants creates the store, and a
    store that does not exist cannot hold a grant.
    """

    from .._grants import host_store_path

    candidates = (
        host_store_path(GRANT_HOST),
        host_store_path(GRANT_HOST, project_root=Path.home()),
    )
    stores: list[Path] = []
    for candidate in candidates:
        if candidate not in stores and candidate.is_file():
            stores.append(candidate)
    return stores


def audit_path(project_root: str | Path | None = None) -> Path:
    """Return the audit log written by the guard extension.

    The guard writes it next to the store it read, so the reported path is
    derived from the same resolution.
    """

    return grants_path(project_root).parent / "audit.jsonl"
