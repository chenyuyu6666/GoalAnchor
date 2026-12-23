"""The GoalAnchor PreToolUse gate for MiniMax Code.

MiniMax Code runs every hook command with exactly one JSON object on stdin.
For ``PreToolUse`` that object uses MiniMax's own event shape, not the Claude
``toolCall.name`` / ``toolCall.args`` shape the Antigravity adapter reads
(verified in ``@mavis/plugin-hooks/dist/runner.js``,
``function serializeHookInput``):

.. code-block:: json

    {
      "hook_event_name": "PreToolUse",
      "tool_name": "write",
      "tool_input": {"path": "a.txt", "content": "..."},
      "tool_use_id": "call_1",
      "session_id": "sess_1",
      "cwd": "C:/work/project",
      "model": "MiniMax-M2",
      "permission_mode": "default"
    }

The gate answers with exactly one JSON object on stdout:

* allow -- ``{}``.  The runtime then keeps its own decision
  (``toolPermissionDecision: "abstain"``), so GoalAnchor neither grants nor
  steals a permission confirmation.
* deny -- ``{"hookSpecificOutput": {"hookEventName": "PreToolUse",
  "permissionDecision": "deny", "permissionDecisionReason": "..."}}``, plus
  exit code 2 and the same reason on stderr.  The runtime reads the structured
  reason on stdout and the exit-code reason on stderr; writing both keeps the
  block effective whichever one the host honours.

Anything else the hook needs to say goes to stderr or to the audit log: the
hook writes nothing but the one JSON object to stdout.

An unexpected error inside the hook has to fail closed: the runtime reads exit
code 2 as a deny, while every other non-zero exit code is only reported as a
hook error and the tool call proceeds
(``@mavis/plugin-hooks/dist/runner.js``, ``runHandler``).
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

from .. import _grants
from . import paths

#: Native MiniMax tools that only read.  Verified against
#: ``@mavis/agent-core/dist/tools/builtin-defs.js`` and
#: ``@mavis/agent-tools/dist/core-tools/defs.js``.
READ_ONLY_TOOLS = frozenset(
    {
        "read",
        "grep",
        "glob",
        "code_review",
        "skill",
        "web_fetch",
        "task_output",
        "task_query",
    }
)

#: Native MiniMax tools that can change the workspace or the agent state.
MUTATING_TOOLS = frozenset({"bash", "write", "edit", "memory", "todowrite"})

#: The prefix MiniMax uses for a Claude-style MCP tool name
#: (``mcp__<server>__<tool>``).
MCP_PREFIX = "mcp__"

#: The MCP server GoalAnchor registers with the host.
TRUSTED_MCP_SERVERS = frozenset({"goalanchor"})

#: MiniMax's generic MCP executor.  Every MCP tool call goes through it, so
#: the call is a mutation unless it targets the GoalAnchor server itself.
MCP_EXECUTOR_TOOLS = frozenset({"mcp_invoke"})

#: MCP tool names that are read-only on their own.
_READ_ONLY_MCP_NAMES = frozenset({"stats", "capabilities"})

#: MCP tool names that only read.  The host does not report whether an MCP
#: tool mutates, so the name is the only signal the gate has; anything that
#: is not recognisably read-only is treated as a mutation.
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
    "web_",
    "stats",
    "capabilities",
)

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

#: The fields of an MCP executor call that carry the server name.
_SERVER_KEYS = ("server", "serverName", "server_name")

#: The fields of an MCP executor call that carry the tool name.
_TOOL_KEYS = ("name", "tool", "toolName", "tool_name")

#: The matcher of the user hook group.  Only these tools reach the gate.
#: The MCP entries belong to it: an MCP tool call can change the workspace,
#: and the host does not report which tool it is.
GATE_MATCHER = "|".join([*sorted(MUTATING_TOOLS), *sorted(MCP_EXECUTOR_TOOLS), r"mcp__.+"])

#: Name of the hook handler; used to replace our own entry idempotently.
GATE_HOOK_NAME = "goalanchor-gate"

#: Name of the session-start handler of the plugin package.
SESSION_HOOK_NAME = "goalanchor-session"

#: Enforcement modes, mirroring the other native host adapters.
ENFORCEMENT_MODES = ("audit", "enforce", "off")

SESSION_CONTEXT = (
    "GoalAnchor is installed as the `goalanchor` Skill. Use it only when a formed "
    "plan, patch or agent conclusion must be verified before investigation or "
    "execution, or when the user explicitly authorizes Autonomous Closure; "
    "ordinary questions and low-risk tasks do not trigger it."
)

_GRANT_REASON = "GoalAnchor gate: exact one-time grant consumed"
_AUDIT_REASON = "GoalAnchor audit mode: no one-time grant covers this operation"
_OFF_REASON = "GoalAnchor gate disabled: mutating tool allowed"
_INTERNAL_ERROR_REASON = (
    "GoalAnchor gate failed closed: the grant store could not be read, so no "
    "mutating tool call is allowed without a one-time grant."
)


def classify(tool_name: str | None) -> str:
    """Return ``"read-only"``, ``"mutating"`` or ``"unknown"``."""

    name = (tool_name or "").strip().lower()
    if name in READ_ONLY_TOOLS:
        return "read-only"
    if name in MUTATING_TOOLS:
        return "mutating"
    if name in MCP_EXECUTOR_TOOLS:
        return "mutating"
    if name.startswith(MCP_PREFIX):
        server, _, tool = name[len(MCP_PREFIX) :].partition("__")
        if server in TRUSTED_MCP_SERVERS:
            return "read-only"
        if _is_read_only_mcp_tool(tool):
            return "read-only"
        return "mutating"
    return "unknown"


def requires_grant(tool_name: str | None) -> bool:
    """Return True when the tool needs an exact one-time grant.

    A mutating tool and an MCP tool call need a grant.  The GoalAnchor MCP
    server is the authority that issues the grants this gate consumes, so
    ``goalanchor_preflight`` has to reach the MCP server: gating it would
    make the gate unreachable.
    """

    return classify(tool_name) == "mutating"


def _scan_server(value: Any, depth: int = 0) -> bool:
    """Return whether a mapping names the GoalAnchor MCP server."""

    if depth > 2 or not isinstance(value, Mapping):
        return False
    for key in _SERVER_KEYS:
        item = value.get(key)
        if isinstance(item, str) and item.strip().lower() == "goalanchor":
            return True
    for item in value.values():
        if isinstance(item, Mapping) and _scan_server(item, depth + 1):
            return True
    return False


def is_exempt(tool_name: str | None, tool_input: Mapping[str, Any] | None = None) -> bool:
    """Return whether the call targets the GoalAnchor MCP server itself.

    Only the fields that carry the server or the tool name are inspected, and
    the server name has to match exactly.  A free-text argument that happens
    to mention GoalAnchor must not unlock the gate.
    """

    name = (tool_name or "").strip().lower()
    if name.startswith(MCP_PREFIX):
        server, _, _tool = name[len(MCP_PREFIX) :].partition("__")
        return server in TRUSTED_MCP_SERVERS
    if name in MCP_EXECUTOR_TOOLS:
        payload = tool_input or {}
        for key in _TOOL_KEYS:
            value = payload.get(key)
            if isinstance(value, str) and value.strip().lower().startswith("goalanchor"):
                return True
        return _scan_server(payload)
    return False


def render_deny(reason: str) -> dict[str, Any]:
    """Return the MiniMax PreToolUse deny object."""

    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def render_session_context() -> dict[str, Any]:
    """Return the MiniMax SessionStart context object."""

    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": SESSION_CONTEXT,
        }
    }


def deny_reason(tool: str) -> str:
    """Return the deny reason, naming the next step the agent has to take."""

    return (
        f"GoalAnchor gate: no one-time grant covers {tool!r} for this exact operation. "
        "Call goalanchor_preflight with an approved PLAN/VERIFY/EXECUTE record for "
        "this operation first, then repeat the same call."
    )


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _tool_input(event: Mapping[str, Any]) -> dict[str, Any]:
    value = event.get("tool_input")
    return dict(value) if isinstance(value, Mapping) else {}


def _project_root(event: Mapping[str, Any]) -> Path:
    """Return the project the turn runs in."""

    raw = _text(event.get("cwd")) or _text(os.environ.get("MINIMAX_PROJECT_DIR"))
    return Path(raw) if raw else Path.cwd()


def _audit(
    path: Path | None,
    event: Mapping[str, Any],
    *,
    tool: str,
    decision: str,
    reason: str,
) -> None:
    """Append one decision to the audit log; never raise."""

    if path is None:
        return
    record = {
        "ts": time.time(),
        "event": event.get("hook_event_name"),
        "session_id": _text(event.get("session_id")) or None,
        "model": _text(event.get("model")) or None,
        "tool": tool,
        "decision": decision,
        "reason": reason,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def consume_grant(
    store_paths: Sequence[Path],
    *,
    session_id: str,
    model: str | None,
    tool: str,
    tool_input: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Consume one matching grant from the first store that holds it.

    The project store comes first so a project keeps its own grants; the home
    store is the one MiniMax Code's own MCP server writes, because the host
    launches a stdio MCP server with the home directory as its working
    directory.  A model of ``None`` means the host did not report one, and the
    grant is then accepted whatever model it is bound to.
    """

    failure: Exception | None = None
    for store in store_paths:
        try:
            grant = _grants.consume(store, session_id, model, tool, tool_input)
        except Exception as exc:  # a broken store must not allow a tool
            failure = failure or exc
            continue
        if grant is not None:
            return grant
    if failure is not None:
        raise failure
    return None


def peek_grant(
    store_paths: Sequence[Path],
    *,
    session_id: str,
    model: str | None,
    tool: str,
    tool_input: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Return a grant that would cover this operation, without consuming it.

    Audit mode exists to tell a covered operation from an uncovered one, so
    it has to look the grant up - without consuming it, because the
    operation it covers has not run yet.
    """

    for store in store_paths:
        try:
            grant = _grants.peek(store, session_id, model, tool, tool_input)
        except Exception:
            continue
        if grant is not None:
            return grant
    return None


def decide(
    event: Mapping[str, Any],
    *,
    enforcement: str = "audit",
    store_paths: Sequence[Path] = (),
    audit_path: Path | None = None,
) -> tuple[str, str | None]:
    """Return ``(decision, reason)`` for one PreToolUse event.

    ``decision`` is ``"allow"`` or ``"deny"``.  A mutating tool without an
    exact one-time grant is denied, and any internal error while looking the
    grant up denies it as well: the gate fails closed.
    """

    tool = _text(event.get("tool_name"))
    if not tool:
        return "allow", None
    tool_input = _tool_input(event)
    if is_exempt(tool, tool_input):
        return "allow", None
    if not requires_grant(tool):
        return "allow", None
    if enforcement == "off":
        _audit(audit_path, event, tool=tool, decision="allow", reason=_OFF_REASON)
        return "allow", None
    if enforcement == "audit":
        covered = peek_grant(
            store_paths,
            session_id=_text(event.get("session_id")),
            model=_text(event.get("model")) or None,
            tool=tool,
            tool_input=tool_input,
        )
        reason = (
            "GoalAnchor audit mode: a one-time grant covers this operation, "
            "which was not consumed"
            if covered is not None
            else _AUDIT_REASON
        )
        _audit(audit_path, event, tool=tool, decision="allow", reason=reason)
        return "allow", None
    session_id = _text(event.get("session_id"))
    # ``None`` means the host did not report a model: the gate must not
    # reject a grant because of a binding it cannot see.
    model = _text(event.get("model")) or None
    try:
        grant = consume_grant(
            store_paths,
            session_id=session_id,
            model=model,
            tool=tool,
            tool_input=tool_input,
        )
    except Exception:
        _audit(
            audit_path,
            event,
            tool=tool,
            decision="deny",
            reason=_INTERNAL_ERROR_REASON,
        )
        return "deny", _INTERNAL_ERROR_REASON
    if grant is not None:
        _audit(audit_path, event, tool=tool, decision="allow", reason=_GRANT_REASON)
        return "allow", None
    reason = deny_reason(tool)
    _audit(audit_path, event, tool=tool, decision="deny", reason=reason)
    return "deny", reason


def _emit(payload: Mapping[str, Any]) -> None:
    # The payload is ASCII-escaped: the runtime decodes stdout as UTF-8 while
    # the hook process may write through a cp1252 console code page.
    sys.stdout.write(json.dumps(payload, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="goalanchor-minimax-code-hook",
        description="GoalAnchor PreToolUse gate for MiniMax Code.",
    )
    parser.add_argument("--enforcement", choices=ENFORCEMENT_MODES, default="audit")
    return parser


def _decide_event(event: Mapping[str, Any], enforcement: str) -> tuple[str, str | None]:
    """Resolve the grant stores of one event and decide on it."""

    root = _project_root(event)
    stores = [paths.grants_path(root)]
    home_store = paths.home_grants_path()
    if home_store != stores[0]:
        stores.append(home_store)
    # Only stores that exist are read: the MCP server that issues the grants
    # creates the store, and a store that does not exist cannot hold a grant.
    existing = [store for store in stores if store.is_file()]
    return decide(
        event,
        enforcement=enforcement,
        store_paths=existing,
        audit_path=paths.audit_path(root),
    )


def main(argv: list[str] | None = None) -> int:
    """Run the gate; exit 0 to allow and 2 to deny."""

    args = _parser().parse_args(argv)
    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except ValueError:
        event = None
    if not isinstance(event, dict):
        # The event cannot be attributed to a tool, so the host keeps its own
        # permission handling.  Never emit an unknown JSON shape.
        _emit({})
        return 0

    name = _text(event.get("hook_event_name"))
    if name == "SessionStart":
        _emit(render_session_context())
        return 0
    if name != "PreToolUse":
        _emit({})
        return 0

    try:
        decision, reason = _decide_event(event, args.enforcement)
    except Exception:
        # The runtime reads exit code 2 as a deny; any other non-zero exit code
        # is reported as a hook error and the tool call proceeds.  An
        # unexpected error therefore has to fail closed.
        _emit(render_deny(_INTERNAL_ERROR_REASON))
        sys.stderr.write(_INTERNAL_ERROR_REASON + "\n")
        sys.stderr.flush()
        return 2
    if decision == "allow":
        _emit({})
        return 0
    text = (reason or deny_reason(_text(event.get("tool_name")))).replace("\r", " ").replace("\n", " ")
    _emit(render_deny(text))
    sys.stderr.write(text + "\n")
    sys.stderr.flush()
    return 2


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
