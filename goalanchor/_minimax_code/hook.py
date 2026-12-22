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

#: The matcher of the user hook group.  Only these tools reach the gate.
GATE_MATCHER = "|".join(sorted(MUTATING_TOOLS))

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
_AUDIT_REASON = "GoalAnchor audit mode: mutating tool allowed without a grant"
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
    return "unknown"


def requires_grant(tool_name: str | None) -> bool:
    """Return True when the tool needs an exact one-time grant.

    Only the verified native mutating tools are gated.  An MCP tool call has
    to reach the MCP server, because ``goalanchor_preflight`` is what issues
    the grant this gate consumes later; gating MCP calls would make the gate
    unreachable.
    """

    return classify(tool_name) == "mutating"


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
    model: str,
    tool: str,
    tool_input: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Consume one matching grant from the first store that holds it.

    The project store comes first so a project keeps its own grants; the home
    store is the one MiniMax Code's own MCP server writes, because the host
    launches a stdio MCP server with the home directory as its working
    directory.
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


def decide(
    event: Mapping[str, Any],
    *,
    enforcement: str = "enforce",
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
    if not requires_grant(tool):
        return "allow", None
    if enforcement == "off":
        _audit(audit_path, event, tool=tool, decision="allow", reason=_OFF_REASON)
        return "allow", None
    if enforcement == "audit":
        _audit(audit_path, event, tool=tool, decision="allow", reason=_AUDIT_REASON)
        return "allow", None
    session_id = _text(event.get("session_id"))
    model = _text(event.get("model")) or "*"
    try:
        grant = consume_grant(
            store_paths,
            session_id=session_id,
            model=model,
            tool=tool,
            tool_input=_tool_input(event),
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
    parser.add_argument("--enforcement", choices=ENFORCEMENT_MODES, default="enforce")
    return parser


def _decide_event(event: Mapping[str, Any], enforcement: str) -> tuple[str, str | None]:
    """Resolve the grant stores of one event and decide on it."""

    root = _project_root(event)
    stores = [paths.grants_path(root)]
    home_store = paths.home_grants_path()
    if home_store != stores[0]:
        stores.append(home_store)
    return decide(
        event,
        enforcement=enforcement,
        store_paths=stores,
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
