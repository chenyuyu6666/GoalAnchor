"""CLI for the WorkBuddy native integration.

The entry point is :func:`main`, which mirrors the shape of the other host
CLIs in this repository: it takes an argument vector, prints one JSON object
and returns a process exit code.  :func:`run` returns the same object without
printing it, for callers that embed the installer.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .install import install, uninstall, verify
from .plugin import DEFAULT_MATCHER

_PROG = "goalanchor workbuddy"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=_PROG,
        description="Install and verify the GoalAnchor gate in WorkBuddy.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    install_parser = sub.add_parser("install", help="install the gate, the plugin and the skill")
    install_parser.add_argument("--scope", choices=("user", "project"), default="project")
    install_parser.add_argument("--project-root", type=Path)
    install_parser.add_argument("--home", type=Path)
    install_parser.add_argument("--enforcement", choices=("audit", "enforce", "off"), default="audit")
    install_parser.add_argument("--matcher", default=DEFAULT_MATCHER)
    install_parser.add_argument("--skill-scope", dest="skill_scopes", action="append",
                                choices=("user", "project"))
    install_parser.add_argument("--no-skill", dest="with_skill", action="store_false", default=True)
    install_parser.add_argument("--no-plugin", dest="with_plugin", action="store_false", default=True)
    install_parser.add_argument("--no-mcp", dest="with_mcp", action="store_false", default=True)
    install_parser.add_argument("--mcp-scope", choices=("user", "project", "off"), default="user")
    install_parser.add_argument("--replace-link", action="store_true")
    install_parser.add_argument("--dry-run", action="store_true")
    install_parser.add_argument("--json", action="store_true")

    verify_parser = sub.add_parser("verify", help="report what the host configuration contains")
    verify_parser.add_argument("--scope", choices=("user", "project"), default="project")
    verify_parser.add_argument("--project-root", type=Path)
    verify_parser.add_argument("--home", type=Path)
    verify_parser.add_argument("--json", action="store_true")

    uninstall_parser = sub.add_parser("uninstall", help="remove what install added")
    uninstall_parser.add_argument("--scope", choices=("user", "project"), default="project")
    uninstall_parser.add_argument("--project-root", type=Path)
    uninstall_parser.add_argument("--home", type=Path)
    uninstall_parser.add_argument("--skill-scope", dest="skill_scopes", action="append",
                                  choices=("user", "project"))
    uninstall_parser.add_argument("--keep-mcp", dest="with_mcp", action="store_false", default=True)
    uninstall_parser.add_argument("--dry-run", action="store_true")
    uninstall_parser.add_argument("--json", action="store_true")
    return parser


def _execute(args: argparse.Namespace) -> dict[str, Any]:
    requested = getattr(args, "skill_scopes", None)
    skill_scopes = tuple(requested) if requested else ("user", "project")
    if args.command == "install":
        return install(
            scope=args.scope,
            project=args.project_root,
            home=args.home,
            enforcement=args.enforcement,
            matcher=args.matcher,
            with_plugin=args.with_plugin,
            with_skill=args.with_skill,
            skill_scopes=skill_scopes,
            with_mcp=args.with_mcp,
            mcp_scope=args.mcp_scope,
            replace_link=args.replace_link,
            dry_run=args.dry_run,
        )
    if args.command == "verify":
        return verify(scope=args.scope, project=args.project_root, home=args.home)
    return uninstall(
        scope=args.scope,
        project=args.project_root,
        home=args.home,
        skill_scopes=skill_scopes,
        with_mcp=args.with_mcp,
        dry_run=args.dry_run,
    )


def run(argv: Sequence[str] | None = None) -> dict[str, Any]:
    """Run one command and return its JSON-able result."""

    return _execute(_parser().parse_args(list(argv) if argv is not None else None))


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command, print its JSON result and return an exit code."""

    args = _parser().parse_args(list(argv) if argv is not None else None)
    try:
        result = _execute(args)
    except (OSError, ValueError, FileExistsError) as exc:
        print(f"{_PROG}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if args.command == "verify" and not result.get("ok"):
        return 1
    return 0


__all__ = ["main", "run"]


if __name__ == "__main__":
    raise SystemExit(main())
