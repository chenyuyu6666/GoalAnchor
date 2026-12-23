"""The WorkBuddy ``PreToolUse`` gate.

WorkBuddy runs a hook as a separate process: it writes one JSON event on
stdin and parses exactly one JSON object from stdout.  The runner therefore
never prints anything else on stdout, and every diagnostic goes to stderr or
to the audit file.

The gate semantics mirror the Antigravity hook, but the event shape is
WorkBuddy's own::

    {"session_id": ..., "transcript_path": ..., "cwd": ...,
     "hook_event_name": "PreToolUse", "tool_name": ..., "tool_input": {...},
     "call_id": ..., "tool_use_id": ...}

Read-only tools are never blocked.  A mutating tool is allowed when the shared
grant store holds a one-time grant for that exact operation, and denied
otherwise.  Any internal error denies a mutating tool: the gate fails closed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .._grants import consume as _consume
from .._grants import peek as _peek
from .paths import MARKER, ROOT_ENV, audit_path, candidate_grant_stores, project_root

#: Tools that change the workspace.  WorkBuddy ships the same set as its own
#: dangerous-tool list (``Bash``, ``PowerShell``, ``Write``, ``Edit``,
#: ``MultiEdit``, ``NotebookEdit``), and the installer writes the same names
#: into the ``settings.json`` matcher.
MUTATING_TOOLS = frozenset(
    {
        "Bash",
        "PowerShell",
        "Edit",
        "Write",
        "MultiEdit",
        "NotebookEdit",
    }
)

#: Tools that only observe.  They are never gated.
READ_ONLY_TOOLS = frozenset(
    {
        "Read",
        "Glob",
        "Grep",
        "LS",
        "WebFetch",
        "WebSearch",
        "Task",
    }
)

#: WorkBuddy exposes MCP tools as ``mcp__<server>__<tool>``.
MCP_PREFIX = "mcp__"

#: The GoalAnchor MCP server is the authority that issues the grants this gate
#: consumes.  Blocking it would make the grant flow impossible to start, so
#: its tools are never gated.
TRUSTED_MCP_SERVERS = frozenset({"goalanchor"})

#: MCP tools whose name starts with one of these only read.  WorkBuddy does
#: not report whether an MCP tool mutates, so the name is the only signal the
#: gate has; anything that is not recognisably read-only is treated as a
#: mutation and needs a grant.
_READ_ONLY_MCP_PREFIXES = (
    "get_",
    "list_",
    "search_",
    "query_",
    "read_",
    "describe_",
    "fetch_",
    "find_",
    "lookup_",
    "show_",
    "view_",
    "grep_",
    "check_",
    "count_",
    "info_",
    "stats",
    "capabilities",
    "web_",
)

#: MCP tool names that are read-only on their own.
_READ_ONLY_MCP_NAMES = frozenset({"stats", "capabilities"})

#: Verbs that change something.  A prefixed name that contains one of them
#: anywhere is a mutation: "search_replace" and "list_files_and_remove" read
#: like a read, and both write.
_MUTATING_VERBS = frozenset(
    {
        "add",
        "apply",
        "commit",
        "create",
        "delete",
        "destroy",
        "drop",
        "edit",
        "execute",
        "install",
        "insert",
        "kill",
        "merge",
        "move",
        "mutate",
        "patch",
        "post",
        "push",
        "put",
        "remove",
        "rename",
        "replace",
        "reset",
        "rm",
        "run",
        "send",
        "set",
        "sync",
        "truncate",
        "update",
        "upload",
        "write",
    }
)


def _is_read_only_mcp_tool(name: str) -> bool:
    """Return whether an MCP tool name reads only."""

    if name in _READ_ONLY_MCP_NAMES:
        return True
    for prefix in _READ_ONLY_MCP_PREFIXES:
        if name.startswith(prefix):
            remainder = name[len(prefix) :].lstrip("_")
            return not any(token in _MUTATING_VERBS for token in remainder.split("_"))
    return False

#: The wildcard the shared grant store understands for an unbound value.
WILDCARD = "*"

#: Model binding override, used when the host does not report the model name.
MODEL_ENV = "GOALANCHOR_WORKBUDDY_MODEL"

_MISSING_TOOL = "GoalAnchor: the event carries no tool call; nothing to gate."


class _StderrParser(argparse.ArgumentParser):
    """An argument parser that never writes to stdout.

    The hook's stdout carries the decision object and nothing else, so even
    ``--help`` and usage errors have to go to stderr.
    """

    def _print_message(self, message: str, file: Any = None) -> None:
        if message:
            super()._print_message(message, sys.stderr)


def _as_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def tool_call(event: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Return the tool name and tool input carried by *event*."""

    name = event.get("tool_name")
    if not isinstance(name, str) or not name.strip():
        alternate = event.get("toolName")
        name = alternate if isinstance(alternate, str) else ""
    args = event.get("tool_input")
    if not isinstance(args, Mapping):
        args = event.get("toolInput")
    return (name.strip() if isinstance(name, str) else ""), _as_mapping(args)


def session_id(event: Mapping[str, Any]) -> str:
    """Return the session identifier the grant store binds to."""

    for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def model_name(event: Mapping[str, Any]) -> str:
    """Return the model the grant store binds to.

    WorkBuddy does not report the model in the hook event, so the binding is
    taken from the event when a host provides it and from
    ``GOALANCHOR_WORKBUDDY_MODEL`` when the user sets it by hand.  Without
    one the binding stays unbound, and the gate then accepts a grant
    whatever model it is bound to - a gate must not reject a grant because
    of a binding it cannot see.
    """

    for key in ("model", "model_name", "modelName"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return os.environ.get(MODEL_ENV, "").strip()


def is_mcp_tool(tool: str) -> bool:
    """Return whether *tool* is an MCP tool call."""

    return tool.startswith(MCP_PREFIX)


def mcp_parts(tool: str) -> tuple[str, str]:
    """Split ``mcp__<server>__<tool>`` into its server and tool parts."""

    if not tool.startswith(MCP_PREFIX):
        return ("", "")
    remainder = tool[len(MCP_PREFIX) :]
    server, separator, name = remainder.partition("__")
    if not separator:
        return ("", remainder)
    return (server, name)


def classify_tool(tool: str) -> str:
    """Classify *tool* as ``mutating``, ``read_only`` or ``unknown``.

    Only the operations this package knows how to gate are classified as
    mutating.  An unknown tool is left to the host's own permission system
    instead of being blocked by a gate that cannot reason about it.
    """

    if not tool:
        return "unknown"
    if tool in READ_ONLY_TOOLS:
        return "read_only"
    if tool in MUTATING_TOOLS:
        return "mutating"
    if is_mcp_tool(tool):
        server, name = mcp_parts(tool)
        if server in TRUSTED_MCP_SERVERS:
            return "read_only"
        if _is_read_only_mcp_tool(name):
            return "read_only"
        return "mutating"
    return "unknown"


def _allow(reason: str) -> dict[str, Any]:
    """Return the WorkBuddy decision object that lets a tool call continue."""

    return {
        "allowed": True,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": reason,
        },
    }


def _deny(reason: str) -> dict[str, Any]:
    """Return the WorkBuddy decision object that rejects a tool call."""

    return {
        "allowed": False,
        "blocking": True,
        "blockSource": "json",
        "message": reason,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        },
    }


def _audit(
    event: Mapping[str, Any],
    root: str | Path | None,
    *,
    tool: str,
    decision: str,
    reason: str,
) -> None:
    """Append one decision to the audit file; failures never block the tool."""

    path = audit_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": time.time(),
            "event": event.get("hook_event_name"),
            "session_id": event.get("session_id"),
            "call_id": event.get("call_id"),
            "tool": tool,
            "decision": decision,
            "reason": reason,
        }
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def _binding_candidates(event: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """Return the ``(conversation_id, model)`` pairs to try, most specific first.

    The shared grant store matches a grant when either side is the wildcard.
    A grant issued without a binding is therefore usable from any session,
    while a grant bound to a session or a model is only usable with that
    exact binding.

    A model of ``None`` means the host did not report one: the gate cannot
    see that binding, so it must not reject a grant because of it.  WorkBuddy
    reports no model, and a grant the agent bound to its own model would
    otherwise never be consumable.
    """

    session = session_id(event)
    model = model_name(event)
    conversations = [session] if session else []
    conversations.append(WILDCARD)
    models: list[str | None] = [model] if model else [None]
    models.append(WILDCARD)
    pairs: list[tuple[str, str | None]] = []
    for conversation in conversations:
        for bound_model in models:
            pair = (conversation, bound_model)
            if pair not in pairs:
                pairs.append(pair)
    return pairs


def peek_grant(
    event: Mapping[str, Any],
    *,
    tool: str,
    tool_input: Mapping[str, Any],
    root: str | Path | None = None,
) -> dict[str, Any] | None:
    """Return a grant that would cover this operation, without consuming it.

    Audit mode exists to tell a covered operation from an uncovered one, so
    it has to look the grant up - without consuming it, because the
    operation it covers has not run yet.
    """

    for store in candidate_grant_stores(root):
        for conversation, bound_model in _binding_candidates(event):
            try:
                grant = _peek(store, conversation, bound_model, tool, tool_input)
            except Exception:
                continue
            if grant is not None:
                return grant
    return None


def consume_grant(
    event: Mapping[str, Any],
    *,
    tool: str,
    tool_input: Mapping[str, Any],
    root: str | Path | None = None,
) -> dict[str, Any] | None:
    """Consume one grant for this exact operation, or return ``None``.

    The gate reads every store the MCP server could have written to: the
    project of the session, the working directory of the host process and the
    user's home directory.  A grant is bound to the session and to the exact
    operation, so reading a second store cannot widen what is authorised.
    """

    for store in candidate_grant_stores(root):
        for conversation, bound_model in _binding_candidates(event):
            grant = _consume(store, conversation, bound_model, tool, tool_input)
            if grant is not None:
                return grant
    return None


def decide_pre_tool_use(
    event: Mapping[str, Any],
    *,
    enforcement: str,
    root: str | Path | None = None,
) -> dict[str, Any]:
    """Return the WorkBuddy decision object for one ``PreToolUse`` event."""

    tool, tool_input = tool_call(event)
    if not tool:
        return _allow(_MISSING_TOOL)
    kind = classify_tool(tool)
    if kind == "read_only":
        return _allow(f"GoalAnchor: '{tool}' only reads; it is never gated.")
    if kind == "unknown":
        return _allow(f"GoalAnchor: '{tool}' is not a gated operation; the host keeps control.")
    if enforcement == "off":
        return _allow("GoalAnchor gate is off; the tool call is not gated.")
    if enforcement == "audit":
        covered = peek_grant(event, tool=tool, tool_input=tool_input, root=root)
        reason = (
            "GoalAnchor audit mode: a one-time grant covers this operation, "
            "which was not consumed"
            if covered is not None
            else "GoalAnchor audit mode: no one-time grant covers this operation"
        )
        _audit(event, root, tool=tool, decision="allow", reason=reason)
        return _allow(reason)
    grant = consume_grant(event, tool=tool, tool_input=tool_input, root=root)
    if grant is not None:
        reason = "GoalAnchor exact-operation grant consumed"
        _audit(event, root, tool=tool, decision="allow", reason=reason)
        return _allow(reason)
    reason = (
        "GoalAnchor gate: no one-time grant for this exact operation. "
        "Call goalanchor_preflight with an approved PLAN/VERIFY/EXECUTE record "
        "for host 'workbuddy' first."
    )
    _audit(event, root, tool=tool, decision="deny", reason=reason)
    return _deny(reason)


def _event_root(event: Mapping[str, Any]) -> Path:
    override = os.environ.get(ROOT_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    cwd = event.get("cwd")
    return project_root(cwd if isinstance(cwd, str) else None)


def _emit(payload: Mapping[str, Any]) -> None:
    """Write exactly one JSON object to stdout.

    The payload is ASCII-escaped so the object survives a console code page
    that cannot encode the reason text.
    """

    try:
        sys.stdout.write(json.dumps(payload, ensure_ascii=True) + "\n")
        sys.stdout.flush()
    except (OSError, ValueError):
        pass


def _parser() -> argparse.ArgumentParser:
    parser = _StderrParser(
        prog="goalanchor-workbuddy-hook",
        description="GoalAnchor PreToolUse gate for WorkBuddy.",
    )
    parser.add_argument("--enforcement", choices=("audit", "enforce", "off"), default="audit")
    parser.add_argument("--model", default=None, help="model binding for the grant store")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the gate for one hook event.

    The process always exits with ``0``: WorkBuddy reads the decision from
    stdout, not from the exit code.
    """

    parser = _parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.model:
        os.environ[MODEL_ENV] = str(args.model)
    try:
        raw = sys.stdin.read()
        event = json.loads(raw) if raw.strip() else {}
        if not isinstance(event, dict):
            raise ValueError("hook event must be a JSON object")
    except Exception:
        # A malformed event cannot be attributed to a tool.  The host applies
        # its normal permission handling instead of an unknown decision.
        _emit({})
        return 0

    name = event.get("hook_event_name")
    if name is not None and name != "PreToolUse":
        _emit({})
        return 0

    try:
        root = _event_root(event)
        _emit(decide_pre_tool_use(event, enforcement=args.enforcement, root=root))
    except Exception:
        tool, _ = tool_call(event)
        if classify_tool(tool) == "mutating":
            _emit(
                _deny(
                    "GoalAnchor hook failed closed: the gate could not evaluate this "
                    "mutating tool call, so it was denied."
                )
            )
        else:
            _emit(_allow("GoalAnchor hook failed; the host keeps control of this tool call."))
    return 0


__all__ = [
    "MARKER",
    "MUTATING_TOOLS",
    "READ_ONLY_TOOLS",
    "classify_tool",
    "consume_grant",
    "decide_pre_tool_use",
    "main",
    "mcp_parts",
    "tool_call",
]


if __name__ == "__main__":
    raise SystemExit(main())
