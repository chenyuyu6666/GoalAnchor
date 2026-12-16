"""CLI for the Antigravity native integration."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .install import install, uninstall, verify


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goalanchor antigravity",
        description="Install and verify GoalAnchor + Graphify in Google Antigravity.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    install_parser = sub.add_parser("install")
    install_parser.add_argument("--scope", choices=("project", "user"), default="project")
    install_parser.add_argument("--project-root", type=Path)
    install_parser.add_argument("--workspace-root", type=Path)
    install_parser.add_argument("--with-graphify", dest="with_graphify", action="store_true", default=True)
    install_parser.add_argument("--no-graphify", dest="with_graphify", action="store_false")
    install_parser.add_argument("--hooks", choices=("audit", "enforce", "off"), default="audit")
    install_parser.add_argument("--migrate-global", action="store_true")
    install_parser.add_argument(
        "--graphify-out",
        type=Path,
        help="Graphify output directory (default: GRAPHIFY_OUT env, existing plugin config, or <repo>/graphify-out)",
    )
    install_parser.add_argument("--dry-run", action="store_true")
    install_parser.add_argument("--json", action="store_true")
    verify_parser = sub.add_parser("verify")
    verify_parser.add_argument("--scope", choices=("project", "user"), default="project")
    verify_parser.add_argument("--project-root", type=Path)
    verify_parser.add_argument("--workspace-root", type=Path)
    verify_parser.add_argument("--graphify-out", type=Path)
    verify_parser.add_argument("--live", action="store_true")
    verify_parser.add_argument("--json", action="store_true")
    uninstall_parser = sub.add_parser("uninstall")
    uninstall_parser.add_argument("--scope", choices=("project", "user"), default="project")
    uninstall_parser.add_argument("--project-root", type=Path)
    uninstall_parser.add_argument("--workspace-root", type=Path)
    uninstall_parser.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "install":
            result = install(
                scope=args.scope,
                project=args.project_root,
                workspace_root=args.workspace_root,
                with_graphify=args.with_graphify,
                hooks=args.hooks,
                migrate_global=args.migrate_global,
                dry_run=args.dry_run,
                graphify_out=args.graphify_out,
            )
        elif args.command == "verify":
            result = verify(
                scope=args.scope,
                project=args.project_root,
                workspace_root=args.workspace_root,
                live=args.live,
                graphify_out=args.graphify_out,
            )
        else:
            result = uninstall(
                scope=args.scope,
                project=args.project_root,
                workspace_root=args.workspace_root,
            )
    except (OSError, ValueError, FileExistsError) as exc:
        print(f"goalanchor antigravity: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if args.command == "verify" and not result.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
