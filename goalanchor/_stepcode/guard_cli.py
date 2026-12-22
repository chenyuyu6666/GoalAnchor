"""Command line helper invoked by the StepCode guard extension.

The extension runs inside the host's Node process, so the grant store is read
through this helper.  Exit code 0 means an exact one-time grant covered the
operation; any other exit code means the caller must block the tool call.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from .._grants import consume

EXIT_ALLOWED = 0
EXIT_DENIED = 3
EXIT_ERROR = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goalanchor._stepcode.guard_cli",
        description="Consume one GoalAnchor grant for a StepCode tool call.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    consume_parser = subparsers.add_parser("consume")
    consume_parser.add_argument("--store", required=True)
    consume_parser.add_argument("--session", default="")
    consume_parser.add_argument("--model", default="")
    consume_parser.add_argument("--tool", required=True)
    consume_parser.add_argument("--input-json", default="{}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command != "consume":  # pragma: no cover - argparse rejects others
        return EXIT_ERROR
    try:
        payload = json.loads(args.input_json or "{}")
    except (TypeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    session = (args.session or "").strip() or "*"
    model = (args.model or "").strip() or "*"
    try:
        grant = consume(args.store, session, model, args.tool, payload)
    except Exception as exc:  # fail closed: a broken store must not allow a tool
        print(f"GoalAnchor: the grant store could not be read ({exc}); blocking the tool call")
        return EXIT_ERROR
    if grant is None:
        print(
            f"GoalAnchor: no one-time grant covers {args.tool!r} for this exact operation. "
            "Run goalanchor_preflight for this operation first."
        )
        return EXIT_DENIED
    return EXIT_ALLOWED


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
