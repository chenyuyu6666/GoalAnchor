"""Filesystem roots WorkBuddy reads.

WorkBuddy keeps its configuration in one directory whose name starts with a
dot: ``%USERPROFILE%\\.workbuddy`` for the user scope and
``<cwd>\\.workbuddy`` for the project scope.  The application exports
``WORKBUDDY_CONFIG_DIR`` to that directory, so that environment override wins
over the home-relative default.  ``CODEBUDDY_CONFIG_DIR`` belongs to the
CodeBuddy CLI and is deliberately not followed.

Only the paths WorkBuddy is documented to read are resolved here.  Nothing in
this module creates a directory, and nothing outside the roots it returns is
ever written.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .._grants import GRANT_STORE_DIRS, STORE_FILE, nearest_project_root

#: The configuration directory name WorkBuddy uses in both scopes.
CONFIG_DIR_NAME = ".workbuddy"

#: Environment variables the application exports to its configuration root.
#:
#: Only ``WORKBUDDY_CONFIG_DIR`` is honoured.  ``CODEBUDDY_CONFIG_DIR`` belongs
#: to the CodeBuddy CLI: the runtime resolves this product's home directory
#: from the product's own ``userDirName`` first and only falls back to
#: ``CODEBUDDY_CONFIG_DIR`` when the product does not define one, so following
#: it here would write the gate into a directory the host never reads.
CONFIG_DIR_ENV = ("WORKBUDDY_CONFIG_DIR",)

#: Environment override for the grant store the hook reads.
GRANTS_ENV = "GOALANCHOR_WORKBUDDY_GRANTS"

#: Environment override for the project root the hook resolves paths against.
ROOT_ENV = "GOALANCHOR_WORKBUDDY_ROOT"

PLUGIN_DIR_NAME = "plugins"
SKILLS_DIR_NAME = "skills"
SETTINGS_FILE = "settings.json"
LOCAL_SETTINGS_FILE = "settings.local.json"
MCP_FILE = "mcp.json"

#: Marker that identifies the GoalAnchor entries inside a host configuration.
#: Every hook command this package writes contains it, so the installer can
#: find its own entries again without touching anybody else's.
MARKER = "goalanchor-workbuddy"

#: The module the hook runner is started from.
HOOK_MODULE = "goalanchor._workbuddy.hook"

#: Every command this package writes contains one of these.
MARKERS = (MARKER, HOOK_MODULE)


def project_root(start: str | Path | None = None) -> Path:
    """Return the nearest directory that looks like a project root."""

    return nearest_project_root(start)


def user_config_root(home: str | Path | None = None) -> Path:
    """Return the user-scope WorkBuddy configuration root.

    An explicit *home* wins, then ``WORKBUDDY_CONFIG_DIR`` when the
    application exports it, and finally the home-relative ``.workbuddy``
    directory.
    """

    if home is not None:
        return Path(home).expanduser() / CONFIG_DIR_NAME
    for name in CONFIG_DIR_ENV:
        value = os.environ.get(name, "").strip()
        if value:
            return Path(value).expanduser()
    return Path.home().expanduser() / CONFIG_DIR_NAME


def project_config_root(project: str | Path | None = None) -> Path:
    """Return the project-scope WorkBuddy configuration root."""

    return project_root(project) / CONFIG_DIR_NAME


def config_root(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> Path:
    """Return the configuration root for *scope*."""

    if scope == "user":
        return user_config_root(home)
    if scope == "project":
        return project_config_root(project)
    raise ValueError("scope must be 'user' or 'project'")


def settings_path(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> Path:
    """Return the ``settings.json`` file the host reads for *scope*."""

    return config_root(scope, project=project, home=home) / SETTINGS_FILE


def local_settings_path(project: str | Path | None = None) -> Path:
    """Return the project-local ``settings.local.json`` override file."""

    return project_config_root(project) / LOCAL_SETTINGS_FILE


def mcp_config_path(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> Path:
    """Return the ``mcp.json`` file the host reads for *scope*."""

    return config_root(scope, project=project, home=home) / MCP_FILE


def skills_root(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
) -> Path:
    """Return the native skills root for *scope*."""

    return config_root(scope, project=project, home=home) / SKILLS_DIR_NAME


def plugin_root(
    scope: str,
    *,
    project: str | Path | None = None,
    home: str | Path | None = None,
    name: str = "goalanchor",
) -> Path:
    """Return the plugin package directory for *scope*."""

    return config_root(scope, project=project, home=home) / PLUGIN_DIR_NAME / name


def grants_path(root: str | Path | None = None) -> Path:
    """Return the shared grant store this host consumes.

    The MCP preflight tool writes grants with
    :func:`goalanchor._grants.host_store_path`, so the hook has to read the
    very same file.  ``GOALANCHOR_WORKBUDDY_GRANTS`` overrides it when the
    user pins an exact path; the launcher does not pin one, because the
    install-time project is not necessarily the project the session runs in.
    """

    override = os.environ.get(GRANTS_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return default_grants_path(root)


def home_grants_path() -> Path:
    """Return the grant store below the user's home directory.

    A host starts the GoalAnchor MCP server with the working directory of its
    own process unless the MCP entry names another one, and that server is
    what issues the grants.  The home directory is therefore a second place a
    grant can land.
    """

    return default_grants_path(Path.home())


def candidate_grant_stores(root: str | Path | None = None) -> list[Path]:
    """Return the grant stores the gate may read, most specific first.

    The grant is written by the MCP server, whose working directory the gate
    cannot see.  Three anchors are plausible and cheap to check: the project
    the session runs in, the working directory of the host process - which is
    where the MCP server starts unless its entry names another directory - and
    the user's home directory.

    Only stores that already exist are returned.  The gate never creates one:
    the MCP server that issues the grants creates the store, and a store that
    does not exist cannot hold a grant.
    """

    override = os.environ.get(GRANTS_ENV, "").strip()
    if override:
        pinned = Path(override).expanduser()
        return [pinned] if pinned.is_file() else []
    candidates = (default_grants_path(root), default_grants_path(), home_grants_path())
    stores: list[Path] = []
    for candidate in candidates:
        if candidate not in stores and candidate.is_file():
            stores.append(candidate)
    return stores


#: The directory this host keeps its grant store in.
HOST_STORE_DIR = GRANT_STORE_DIRS[CONFIG_DIR_NAME[1:]]


def default_grants_path(root: str | Path | None = None) -> Path:
    """Return the grant store path for *root*, ignoring the environment."""

    base = project_root(root)
    return base / ".goalanchor" / HOST_STORE_DIR / STORE_FILE


def store_path(root: str | Path | None = None) -> Path:
    """Return the grant store this host uses, honouring the override.

    The MCP server that issues the grants resolves the store through the
    same function, so a pinned path applies to both sides.  Pinning only the
    gate would guarantee a mismatch.
    """

    override = os.environ.get(GRANTS_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    return default_grants_path(root)


def audit_path(root: str | Path | None = None) -> Path:
    """Return the JSONL audit file the hook appends decisions to."""

    return project_root(root) / ".goalanchor" / "workbuddy" / "audit.jsonl"


def python_executable(root: str | Path | None = None) -> str:
    """Return the interpreter that should run the hook and the MCP server."""

    base = project_root(root)
    for candidate in (base / ".venv" / "Scripts" / "python.exe", base / ".venv" / "bin" / "python"):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def user_scope_interpreter(root: str | Path | None = None) -> str:
    """Return an interpreter that does not live in the install-time project.

    A user scope installation serves every project of the user, so it must
    not run on the virtual environment of the checkout it was installed
    from: that checkout can be moved or deleted, and a launcher whose
    interpreter is gone cannot start the gate - the host then blocks every
    mutating tool call.

    The base interpreter of a virtual environment is outside the project, so
    it survives the checkout; when even that cannot be found, the
    interpreter on ``PATH`` is the last resort.
    """

    base = project_root(root)
    candidate = Path(sys.executable)
    try:
        inside_project = candidate.resolve().is_relative_to(base.resolve())
    except (OSError, ValueError):
        inside_project = False
    if not inside_project:
        return sys.executable
    base_prefix = Path(sys.base_prefix)
    for name in ("python.exe", "python"):
        fallback = base_prefix / name
        if fallback.is_file():
            return str(fallback)
    return "python"
