"""Command line entry point for the StepCode native integration."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import install as installer


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goalanchor stepcode",
        description="Install GoalAnchor into StepCode as a native integration.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("install", "install the guard extension, review profiles, plugin and MCP server"),
        ("verify", "report what is currently installed"),
        ("uninstall", "remove the files GoalAnchor owns"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--scope", choices=("user", "project"), default="user")
        sub.add_argument("--project-root", type=Path)
        sub.add_argument("--home", type=Path)
        sub.add_argument("--json", action="store_true")
        if name == "install":
            sub.add_argument("--source", type=Path, help="skill source directory")
            sub.add_argument("--python", help="interpreter that starts the MCP server")
            sub.add_argument(
                "--enforcement",
                choices=("audit", "enforce", "off"),
                default="audit",
                help="audit records the decisions, enforce blocks without a grant",
            )
            sub.add_argument("--no-guard", action="store_true")
            sub.add_argument("--no-agents", action="store_true")
            sub.add_argument("--no-plugin", action="store_true")
            sub.add_argument("--no-mcp", action="store_true")
            sub.add_argument("--dry-run", action="store_true")
        if name == "uninstall":
            sub.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "install":
            result = installer.install(
                scope=args.scope,
                project_root=args.project_root,
                home=args.home,
                skill_source=args.source,
                python=args.python,
                enforcement=args.enforcement,
                with_guard=not args.no_guard,
                with_agents=not args.no_agents,
                with_plugin=not args.no_plugin,
                with_mcp=not args.no_mcp,
                dry_run=args.dry_run,
            )
        elif args.command == "verify":
            result = installer.verify(
                scope=args.scope,
                project_root=args.project_root,
                home=args.home,
            )
        else:
            result = installer.uninstall(
                scope=args.scope,
                project_root=args.project_root,
                home=args.home,
                dry_run=args.dry_run,
            )
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"goalanchor: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
