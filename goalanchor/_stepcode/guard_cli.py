"""Command line helper invoked by the StepCode guard extension.

The extension runs inside the host's Node process, so the grant store is read
through this helper.  Exit code 0 means the tool call may continue; any other
exit code means the caller must block the tool call.

The helper knows the three enforcement modes the other native adapters use:

``enforce``
    A mutating operation needs an exact one-time grant.  The grant is
    consumed, so it cannot be used twice.
``audit``
    The grant store is *not* consumed and the tool call is always allowed.
    The decision is recorded, so the rollout can be observed before it is
    enforced.
``off``
    The gate is disabled.  Nothing is read and nothing is recorded.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .._grants import consume, peek

EXIT_ALLOWED = 0
EXIT_DENIED = 3
EXIT_ERROR = 2

#: Enforcement modes, mirroring the other native host adapters.
ENFORCEMENT_MODES = ("audit", "enforce", "off")

#: The host this helper serves.
HOST = "stepcode"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goalanchor._stepcode.guard_cli",
        description="Consume one GoalAnchor grant for a StepCode tool call.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    consume_parser = subparsers.add_parser("consume")
    consume_parser.add_argument(
        "--store",
        default=None,
        help="grant store; resolved from the working directory when omitted",
    )
    consume_parser.add_argument("--enforcement", choices=ENFORCEMENT_MODES, default="enforce")
    consume_parser.add_argument("--session", default="")
    consume_parser.add_argument("--model", default="")
    consume_parser.add_argument("--tool", required=True)
    consume_parser.add_argument("--input-json", default="{}")
    return parser


def resolve_store(store: str | None = None) -> Path:
    """Return the grant store the gate reads.

    Without an explicit path the store is resolved from the working
    directory of the host, which is the directory the MCP server that issues
    the grants runs in as well.  A store pinned at install time would freeze
    the install-time project into every later session.
    """

    if store:
        return Path(store).expanduser()
    from .._grants import host_store_path

    return host_store_path(HOST)


def resolve_stores(store: str | None = None) -> list[Path]:
    """Return the grant stores the gate may read, most specific first.

    The grant is written by the MCP server, whose working directory the gate
    cannot see.  Two anchors are plausible and cheap to check: the working
    directory of the host process - where the MCP server starts unless its
    entry names another directory - and the user's home directory.

    Only stores that already exist are returned.  The gate never creates one:
    the MCP server that issues the grants creates the store, and a store that
    does not exist cannot hold a grant.
    """

    if store:
        # An explicitly pinned store is used whether or not it exists yet.
        return [Path(store).expanduser()]
    from .._grants import host_store_path

    candidates = (host_store_path(HOST), host_store_path(HOST, project_root=Path.home()))
    stores: list[Path] = []
    for candidate in candidates:
        if candidate not in stores and candidate.is_file():
            stores.append(candidate)
    return stores


def audit_path(store: Path) -> Path:
    """Return the audit file the gate appends its decisions to."""

    return store.parent / "audit.jsonl"


def _audit(
    store: Path,
    *,
    session: str,
    model: str | None,
    tool: str,
    decision: str,
    reason: str,
    enforcement: str,
) -> None:
    """Append one decision to the audit file; never raise."""

    record: dict[str, Any] = {
        "ts": time.time(),
        "host": HOST,
        "session_id": session,
        "model": model or None,
        "tool": tool,
        "decision": decision,
        "reason": reason,
        "enforcement": enforcement,
    }
    try:
        path = audit_path(store)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def _deny_reason(tool: str) -> str:
    return (
        f"GoalAnchor: no one-time grant covers {tool!r} for this exact operation. "
        "Run goalanchor_preflight for this operation first."
    )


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
    # ``None`` means the host did not report a model: the gate must not
    # reject a grant because of a binding it cannot see.
    model = (args.model or "").strip() or None
    enforcement = args.enforcement or "enforce"

    if enforcement == "off":
        return EXIT_ALLOWED

    try:
        store = resolve_store(args.store)
    except Exception as exc:  # fail closed: a broken store must not allow a tool
        print(f"GoalAnchor: the grant store could not be resolved ({exc}); blocking the tool call")
        return EXIT_ERROR

    stores = resolve_stores(args.store)
    if enforcement == "audit":
        # Audit mode never blocks: it records what the gate would have done.
        covered = None
        for candidate in stores:
            try:
                covered = peek(candidate, session, model, args.tool, payload)
            except Exception as exc:
                print(f"GoalAnchor: the grant store could not be read ({exc}); blocking the tool call")
                return EXIT_ERROR
            if covered is not None:
                break
        reason = (
            "GoalAnchor audit mode: a one-time grant covers this operation, "
            "which was not consumed"
            if covered is not None
            else f"GoalAnchor audit mode: {_deny_reason(args.tool)}"
        )
        _audit(
            store,
            session=session,
            model=model,
            tool=args.tool,
            decision="allow",
            reason=reason,
            enforcement=enforcement,
        )
        return EXIT_ALLOWED

    if not stores:
        # No store holds a grant: nothing was ever issued for this host.
        reason = _deny_reason(args.tool)
        _audit(
            store,
            session=session,
            model=model,
            tool=args.tool,
            decision="deny",
            reason=reason,
            enforcement=enforcement,
        )
        print(reason)
        return EXIT_DENIED

    for candidate in stores:
        try:
            grant = consume(candidate, session, model, args.tool, payload)
        except Exception as exc:  # fail closed: a broken store must not allow a tool
            print(f"GoalAnchor: the grant store could not be read ({exc}); blocking the tool call")
            return EXIT_ERROR
        if grant is not None:
            break
    if grant is None:
        reason = _deny_reason(args.tool)
        _audit(
            store,
            session=session,
            model=model,
            tool=args.tool,
            decision="deny",
            reason=reason,
            enforcement=enforcement,
        )
        print(reason)
        return EXIT_DENIED
    _audit(
        store,
        session=session,
        model=model,
        tool=args.tool,
        decision="allow",
        reason="GoalAnchor: exact one-time grant consumed",
        enforcement=enforcement,
    )
    return EXIT_ALLOWED


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
