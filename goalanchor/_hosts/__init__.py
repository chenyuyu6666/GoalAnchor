"""Host-native registration for the lightweight Agent Skills hosts.

WorkBuddy, MiniMax Code and StepCode all load the portable GoalAnchor Skill
from their own directory and all read MCP servers from their own config file.
This package registers the read-only GoalAnchor MCP server in those configs
and leaves everything else the user configured untouched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .mcp_json import register_mcp_json
from .stepcode import register_stepcode

MCP_TARGETS: tuple[str, ...] = ("workbuddy", "minimax", "stepcode")

__all__ = ["MCP_TARGETS", "register_mcp"]


def register_mcp(
    target: str,
    *,
    scope: str = "user",
    project_root: str | Path | None = None,
    home: str | Path | None = None,
    python: str = "python",
    register_skills: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Register the GoalAnchor MCP server with one host.

    WorkBuddy and MiniMax Code discover MCP servers from ``<home>/mcp.json``.
    StepCode discovers them from ``<home>/.stepcode/config.toml``; its
    ``config.toml`` is per scope, so a project run writes the project file and
    never the global one.
    """

    from ..compat import HOSTS, resolve_destination

    normalized = target.strip().lower()
    if normalized not in MCP_TARGETS:
        allowed = ", ".join(MCP_TARGETS)
        raise ValueError(f"unknown MCP target {target!r}; choose one of: {allowed}")
    if scope not in {"user", "project"}:
        raise ValueError("scope must be 'user' or 'project'")

    spec = HOSTS[normalized]
    home_path = Path(home).expanduser() if home is not None else Path.home()

    skill_root: Path | None = None
    if normalized == "stepcode":
        if scope == "user":
            config_root = home_path / spec.user_dir
        else:
            if project_root is None:
                raise ValueError("project scope requires project_root")
            project_skills = (
                Path(project_root).expanduser().resolve() / Path(*spec.project_dir)
            )
            config_root = project_skills.parent
        # StepCode discovers the skills root next to the goalanchor directory on
        # its own, so the array entry stays opt-in: listing it as well would
        # register the same skill twice.
        skill_root = resolve_destination(
            "stepcode",
            scope=scope,
            project_root=project_root,
            home=home_path,
        ).parent
        if not register_skills:
            skill_root = None
        result = register_stepcode(
            config_root / "config.toml",
            python=python,
            skill_root=skill_root,
            dry_run=dry_run,
        )
    else:
        config_root = home_path / spec.user_dir
        result = register_mcp_json(
            config_root / "mcp.json",
            python=python,
            host=normalized,
            dry_run=dry_run,
        )

    return {
        "target": normalized,
        "scope": scope,
        "dry_run": dry_run,
        "python": python,
        "skill_root": str(skill_root) if skill_root is not None else None,
        **result,
    }
