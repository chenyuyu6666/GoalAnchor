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
(``@mavis/plugin-hooks/dist/runner.js``, ``runHandler``).  The launcher that
starts the gate has to fail closed for the same reason: a launcher that
cannot import GoalAnchor denies the call instead of crashing, because a
crash is a fail-open.

The gate registers *without* a matcher.  The host matches a matcher as a
list of exact alternatives and never as a regular expression, so a pattern
would silently let every ``mcp__<server>__<tool>`` call bypass the gate;
without a matcher the host runs the handler for every tool call and
:func:`classify` decides which of them need a grant.
"""

from __future__ import annotations

import argparse
import json
import os
import re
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

#: Prefix of the GoalAnchor MCP tools.  The host allocates a runtime name per
#: source, so the *server* part of a tool name may carry a suffix; the tool
#: part is the part GoalAnchor owns.
GOALANCHOR_TOOL_PREFIX = "goalanchor_"

#: The host disambiguates a server name when the same server is registered
#: from more than one source: "goalanchor_2" is the same server as
#: "goalanchor" (``~/.minimax/.builtin-skills/.../mcode-browser/SKILL.md``:
#: "the prefix is allocated by the host's name registry and may carry a
#: suffix such as ``_2``").
_SERVER_SUFFIX = re.compile(r"_\d+$")

#: MiniMax's generic MCP executor.  Every MCP tool call goes through it, so
#: the call is a mutation unless it targets the GoalAnchor server itself.
MCP_EXECUTOR_TOOLS = frozenset({"mcp_invoke"})

#: MCP tool names that are read-only on their own.
_READ_ONLY_MCP_NAMES = frozenset({"stats", "capabilities"})

#: Tokens that only read.  A name is read-only when it carries no mutating
#: token and at least one of these.  The host does not report whether an MCP
#: tool mutates, so the name is the only signal the gate has.
_READ_ONLY_TOKENS = frozenset(
    {
        "browse",
        "capabilities",
        "check",
        "compare",
        "count",
        "describe",
        "diff",
        "echo",
        "fetch",
        "find",
        "get",
        "grep",
        "info",
        "inspect",
        "list",
        "lookup",
        "plot",
        "query",
        "read",
        "search",
        "show",
        "stats",
        "status",
        "summarize",
        "view",
        "web",
    }
)

#: Verbs that change something.  A name that carries one of them in any of its
#: tokens is a mutation: "search_replace" and "list_files_and_remove" read
#: like a read, and both write.  "web_publish" and "web_deploy" read like a
#: fetch, and both publish.
_MUTATING_VERBS = frozenset(
    {
        "add",
        "apply",
        "approve",
        "archive",
        "assign",
        "attach",
        "bind",
        "broadcast",
        "build",
        "cancel",
        "clear",
        "clone",
        "commit",
        "configure",
        "connect",
        "create",
        "deactivate",
        "decrement",
        "delete",
        "deploy",
        "destroy",
        "detach",
        "disable",
        "discard",
        "disconnect",
        "distribute",
        "drop",
        "edit",
        "enable",
        "encrypt",
        "execute",
        "export",
        "grant",
        "import",
        "increment",
        "insert",
        "install",
        "invalidate",
        "issue",
        "kill",
        "link",
        "lock",
        "manage",
        "merge",
        "migrate",
        "modify",
        "mount",
        "move",
        "mutate",
        "overwrite",
        "patch",
        "post",
        "prepare",
        "print",
        "provision",
        "publish",
        "purge",
        "push",
        "put",
        "rebuild",
        "reconfigure",
        "redeploy",
        "reindex",
        "release",
        "reload",
        "relocate",
        "remove",
        "rename",
        "reorder",
        "replace",
        "reset",
        "resize",
        "restore",
        "restart",
        "resume",
        "retract",
        "revert",
        "revoke",
        "rewrite",
        "rm",
        "rollback",
        "rotate",
        "run",
        "save",
        "scale",
        "schedule",
        "seal",
        "send",
        "set",
        "share",
        "shutdown",
        "sign",
        "submit",
        "subscribe",
        "swap",
        "sync",
        "terminate",
        "transfer",
        "truncate",
        "unbind",
        "undo",
        "unfollow",
        "uninstall",
        "unlink",
        "unmount",
        "unpublish",
        "unregister",
        "unsubscribe",
        "upgrade",
        "upload",
        "withdraw",
        "write",
    }
)

#: Mutating verbs that also start a compound verb: "writefile", "created" and
#: "uploaded" are mutations too.  Only verbs that cannot start an ordinary
#: noun belong here, so "address" and "settings" stay read-only.
_MUTATING_VERB_PREFIXES = (
    "create",
    "delete",
    "deploy",
    "destroy",
    "insert",
    "install",
    "mutate",
    "overwrite",
    "publish",
    "remove",
    "rename",
    "replace",
    "revoke",
    "submit",
    "transfer",
    "truncate",
    "uninstall",
    "update",
    "upload",
    "write",
)


def _is_mutating_token(token: str) -> bool:
    """Return whether a token of an MCP tool name names a mutation."""

    if token in _MUTATING_VERBS:
        return True
    return any(token.startswith(prefix) for prefix in _MUTATING_VERB_PREFIXES)


def _is_read_only_mcp_tool(name: str) -> bool:
    """Return whether an MCP tool name reads only.

    The host does not report whether an MCP tool mutates, so the name is the
    only signal the gate has.  A name that carries a mutating verb in any of
    its tokens is a mutation - "search_replace" and "list_files_and_remove"
    read like a read, and both write.  A name that carries a read-only verb
    and no mutating verb only reads.  Every other name is a mutation: a name
    the gate cannot read is not a name it may trust.
    """

    if name in _READ_ONLY_MCP_NAMES:
        return True
    tokens = [token for token in name.lower().split("_") if token]
    if not tokens:
        return False
    if any(_is_mutating_token(token) for token in tokens):
        return False
    return any(token in _READ_ONLY_TOKENS for token in tokens)


#: The fields of an MCP executor call that carry the server name.
_SERVER_KEYS = ("server", "serverName", "server_name")

#: The fields of an MCP executor call that carry the tool name.
_TOOL_KEYS = ("name", "tool", "toolName", "tool_name")

#: The matcher the gate registers with.
#:
#: The host matches a matcher as a list of exact alternatives - "separate
#: exact alternatives with ``|``" (``~/.minimax/.builtin-skills/
#: minimax-code-product/references/hooks.md``) - and never as a regular
#: expression.  A pattern like ``mcp__.+`` therefore never matches, and every
#: ``mcp__<server>__<tool>`` call would silently bypass the gate.
#:
#: The gate registers *without* a matcher: the host then runs it for every
#: tool call, and :func:`classify` decides which of them need a grant.  The
#: cost is one gate process per tool call, which the host's own timeouts
#: cover.
GATE_MATCHER: str | None = None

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
_REPEAT_REASON = (
    "GoalAnchor gate: this tool call was already authorised by the other "
    "handler of the same event"
)
_CONFIG_ERROR_REASON = (
    "GoalAnchor gate configuration error: the enforcement mode is not one of "
    "audit, enforce or off, so no mutating tool call is allowed."
)

#: How long a consumed grant stays recorded as the claim of one tool call.
_CLAIM_TTL = 3600.0


class EnforcementModeError(ValueError):
    """Raised when the enforcement mode is not one of the known modes."""


def _normalise_enforcement(enforcement: str) -> str:
    """Return the enforcement mode, or raise for an unknown one.

    An unknown mode must not fall through to the enforce branch: a
    mistyped mode would turn the gate into a blanket deny that reports a
    missing grant instead of the configuration error that actually happened.
    """

    mode = (enforcement or "").strip().lower()
    if mode not in ENFORCEMENT_MODES:
        raise EnforcementModeError(
            f"unknown enforcement mode {enforcement!r}; expected one of "
            f"{', '.join(ENFORCEMENT_MODES)}"
        )
    return mode


def _server_is_goalanchor(server: str) -> bool:
    """Return whether a server name is GoalAnchor's own MCP server.

    The host allocates a runtime name per source, so the same server can be
    registered under a disambiguated name ("goalanchor_2").  That is the same
    server, not a different one, so the suffix is normalised away before the
    name is compared.  Without this the grant issuer would be classified as a
    mutation, and in enforce mode no grant could ever be issued.
    """

    return _SERVER_SUFFIX.sub("", server.strip().lower()) in TRUSTED_MCP_SERVERS


def _tool_is_goalanchor(tool: str) -> bool:
    """Return whether an MCP tool name belongs to GoalAnchor's own server."""

    return tool.strip().lower().startswith(GOALANCHOR_TOOL_PREFIX)


def _names_goalanchor(value: str) -> bool:
    """Return whether a name names GoalAnchor's own server or tool."""

    name = value.strip().lower()
    return name in TRUSTED_MCP_SERVERS or name.startswith(GOALANCHOR_TOOL_PREFIX)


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
        if _server_is_goalanchor(server) or _tool_is_goalanchor(tool):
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


def _payload_server(payload: Mapping[str, Any]) -> str | None:
    """Return the server name an MCP executor payload names, if any.

    Only the top level of the payload is inspected.  The payload of the
    generic executor is ``{"tool_name": ..., "arguments": {...}}``, and the
    arguments belong to the called tool: a server name in there is an
    argument of that tool, not the server the executor reaches.
    """

    for key in _SERVER_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def is_exempt(tool_name: str | None, tool_input: Mapping[str, Any] | None = None) -> bool:
    """Return whether the call targets the GoalAnchor MCP server itself.

    Only the fields that carry the server or the tool name are inspected, and
    the server name has to name GoalAnchor's own server.  A free-text
    argument that happens to mention GoalAnchor must not unlock the gate:
    the arguments of the called tool are not the server the executor
    reaches.
    """

    name = (tool_name or "").strip().lower()
    if name.startswith(MCP_PREFIX):
        server, _, tool = name[len(MCP_PREFIX) :].partition("__")
        return _server_is_goalanchor(server) or _tool_is_goalanchor(tool)
    if name in MCP_EXECUTOR_TOOLS:
        payload = tool_input or {}
        for key in _TOOL_KEYS:
            value = payload.get(key)
            if isinstance(value, str) and _names_goalanchor(value):
                return True
        named = _payload_server(payload)
        return named is not None and _server_is_goalanchor(named)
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


def _claim_key(
    event: Mapping[str, Any], tool: str, tool_input: Mapping[str, Any]
) -> str | None:
    """Return the identity of one tool call, if the host reported one.

    The host runs the handlers of the user-scope and the project-scope hook
    file for one event together, so the same tool call reaches the gate
    twice.  The identity of the call lets the second handler recognise that
    the first one already consumed a grant for it.  The operation signature
    belongs to the key: a different operation is a different call, even when
    the host reuses an identifier for it.
    """

    tool_use_id = _text(event.get("tool_use_id"))
    if not tool_use_id:
        return None
    session_id = _text(event.get("session_id"))
    return "\x00".join((session_id, tool_use_id, _grants.signature(tool, tool_input)))


def _read_claims(path: Path | None) -> list[dict[str, Any]]:
    """Return the recorded claims of consumed grants."""

    if path is None or not path.is_file():
        return []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    records: list[dict[str, Any]] = []
    for line in raw.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def _claim_stamp(record: Mapping[str, Any]) -> float:
    try:
        return float(record.get("ts") or 0)
    except (TypeError, ValueError):
        return 0.0


def _claimed(path: Path | None, key: str | None) -> bool:
    """Return whether this tool call already consumed a grant."""

    if path is None or key is None:
        return False
    now = time.time()
    for record in _read_claims(path):
        if record.get("key") != key:
            continue
        if now - _claim_stamp(record) <= _CLAIM_TTL:
            return True
    return False


def _write_claim(path: Path | None, key: str | None) -> None:
    """Record that one tool call consumed a grant; never raise."""

    if path is None or key is None:
        return
    now = time.time()
    records = [
        record
        for record in _read_claims(path)
        if now - _claim_stamp(record) <= _CLAIM_TTL
    ]
    records.append({"key": key, "ts": now})
    payload = "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        temporary.write_text(payload, encoding="utf-8", newline="\n")
        os.replace(temporary, path)
    except OSError:
        pass


def decide(
    event: Mapping[str, Any],
    *,
    enforcement: str = "audit",
    store_paths: Sequence[Path] = (),
    audit_path: Path | None = None,
    claims_path: Path | None = None,
) -> tuple[str, str | None]:
    """Return ``(decision, reason)`` for one PreToolUse event.

    ``decision`` is ``"allow"`` or ``"deny"``.  A mutating tool without an
    exact one-time grant is denied, and any internal error while looking the
    grant up denies it as well: the gate fails closed.
    """

    mode = _normalise_enforcement(enforcement)
    tool = _text(event.get("tool_name"))
    if not tool:
        return "allow", None
    tool_input = _tool_input(event)
    if is_exempt(tool, tool_input):
        return "allow", None
    if not requires_grant(tool):
        return "allow", None
    if mode == "off":
        _audit(audit_path, event, tool=tool, decision="allow", reason=_OFF_REASON)
        return "allow", None
    if mode == "audit":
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
    # The host runs the handlers of the user-scope and the project-scope hook
    # file for one event together.  The second handler finds no grant left,
    # so the first one records the call it authorised and the second one
    # recognises it.
    claim = _claim_key(event, tool, tool_input)
    if _claimed(claims_path, claim):
        _audit(audit_path, event, tool=tool, decision="allow", reason=_REPEAT_REASON)
        return "allow", None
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
        _write_claim(claims_path, claim)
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
    # Only stores that exist are read: the MCP server that issues the grants
    # creates the store, and a store that does not exist cannot hold a grant.
    return decide(
        event,
        enforcement=enforcement,
        store_paths=paths.candidate_grant_stores(root),
        audit_path=paths.audit_path(root),
        claims_path=paths.claims_path(root),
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
    except EnforcementModeError as exc:
        # A mistyped enforcement mode is a configuration error, not a
        # missing grant.  It still has to fail closed.
        text = f"{_CONFIG_ERROR_REASON} ({exc})"
        _emit(render_deny(text))
        sys.stderr.write(text + "\n")
        sys.stderr.flush()
        return 2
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
