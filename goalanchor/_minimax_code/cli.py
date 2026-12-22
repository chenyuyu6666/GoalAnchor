"""Command line entry point for the MiniMax Code native integration.

``run`` is the module level entry point a host adapter wires into
``goalanchor/compat.py``: it returns the process exit code together with the
JSON-able result dict.  ``main`` is the same thing with the result printed.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from . import install as installer

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_NOT_INSTALLED = 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goalanchor minimax-code",
        description="Install GoalAnchor into MiniMax Code as a native integration.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("install", "install the plugin package, the PreToolUse gate and the Skill"),
        ("verify", "report what is currently installed"),
        ("uninstall", "remove the files GoalAnchor owns"),
    ):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--scope", choices=("user", "project"), default="user")
        sub.add_argument("--project-root", type=Path)
        sub.add_argument("--home", type=Path)
        sub.add_argument("--data-dir", type=Path, help="override the MiniMax Code data root")
        sub.add_argument("--profile", help="use the <DATA_DIR>-<profile> data root")
        sub.add_argument("--agent", default="mavis", help="agent whose skill root is written")
        sub.add_argument("--json", action="store_true", help="print the result as JSON (default)")
        if name == "install":
            sub.add_argument("--source", type=Path, help="skill source directory")
            sub.add_argument("--python", help="interpreter that starts the MCP server and the gate")
            sub.add_argument(
                "--enforcement",
                choices=("audit", "enforce", "off"),
                default="audit",
                help="audit records the decisions, enforce blocks without a grant",
            )
            sub.add_argument("--no-plugin", action="store_true")
            sub.add_argument("--no-hooks", action="store_true")
            sub.add_argument("--no-skill", action="store_true")
            sub.add_argument(
                "--user-mcp",
                action="store_true",
                help="also register the MCP server in <DATA_DIR>/mcp.json",
            )
            sub.add_argument("--dry-run", action="store_true")
        if name == "uninstall":
            sub.add_argument("--dry-run", action="store_true")
    return parser


def run(argv: Sequence[str] | None = None) -> tuple[int, dict[str, object]]:
    """Run one subcommand; return the exit code and the JSON-able result."""

    args = _parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "install":
            result = installer.install(
                scope=args.scope,
                project_root=args.project_root,
                home=args.home,
                data_dir=args.data_dir,
                profile=args.profile,
                agent=args.agent,
                skill_source=args.source,
                python=args.python,
                enforcement=args.enforcement,
                with_plugin=not args.no_plugin,
                with_hooks=not args.no_hooks,
                with_skill=not args.no_skill,
                with_user_mcp=args.user_mcp,
                dry_run=args.dry_run,
            )
            return EXIT_OK, result
        if args.command == "verify":
            result = installer.verify(
                scope=args.scope,
                project_root=args.project_root,
                home=args.home,
                data_dir=args.data_dir,
                profile=args.profile,
                agent=args.agent,
            )
            return (EXIT_OK if result.get("ok") else EXIT_NOT_INSTALLED), result
        result = installer.uninstall(
            scope=args.scope,
            project_root=args.project_root,
            home=args.home,
            data_dir=args.data_dir,
            profile=args.profile,
            agent=args.agent,
            dry_run=args.dry_run,
        )
        return EXIT_OK, result
    except (OSError, ValueError, FileExistsError) as exc:
        return EXIT_ERROR, {"error": f"{type(exc).__name__}: {exc}"}


def main(argv: Sequence[str] | None = None) -> int:
    """Run one subcommand and print the result as JSON."""

    code, result = run(argv)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
