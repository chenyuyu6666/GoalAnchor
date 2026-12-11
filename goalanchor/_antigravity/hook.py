"""Antigravity lifecycle hook runner.

The command launcher installed by GoalAnchor passes ``--mode gate`` or
``--mode graphify``. The runner reads exactly one JSON event from stdin and
writes exactly one JSON object to stdout; Antigravity parses stdout strictly.

Gate mode is deliberately small and fail-safe: read-only tools are allowed,
mutating tools require a one-time grant previously issued by the
``goalanchor_preflight`` MCP tool. Audit mode records the decision but allows
the call, which is the safe first installation mode.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import grants
from .paths import audit_path, graph_json, graphify_executable, project_root

MUTATING_TOOLS = frozenset(
    {
        "run_command",
        "execute_command",
        "write_file",
        "write_to_file",
        "create_file",
        "replace_file_content",
        "multi_replace_file_content",
        "edit_file",
        "delete_file",
        "rename_file",
    }
)

_READ_ONLY_PREFIXES = (
    "view_",
    "read_",
    "list_",
    "search_",
    "grep_",
    "get_",
    "query_",
    "browser_",
)

_GRAPHIFY_REMINDER = (
    "This project has a Graphify code+docs graph. Antigravity exposes MCP tools "
    "as lazy tools: call call_mcp_tool with ServerName \"goalanchor_graphify\", "
    "ToolName \"graph_stats\", Arguments {} first. Then use query_graph/"
    "get_node/get_neighbors through call_mcp_tool before broad file reads. Use "
    "local search only when the graph does not answer the question."
)


def _tool_call(event: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    raw = event.get("toolCall")
    if not isinstance(raw, Mapping):
        return "", {}
    name = raw.get("name")
    args = raw.get("args")
    return (name if isinstance(name, str) else "", dict(args) if isinstance(args, Mapping) else {})


def _is_read_only(tool: str) -> bool:
    return tool.startswith(_READ_ONLY_PREFIXES) or tool in {"web_search", "read_url", "call_mcp_tool"}


def _event_root(event: Mapping[str, Any]) -> Path:
    override = os.environ.get("GOALANCHOR_ANTIGRAVITY_ROOT", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    workspaces = event.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str):
        return project_root(workspaces[0])
    cwd = event.get("cwd")
    return project_root(cwd if isinstance(cwd, str) else None)


def _audit(event: Mapping[str, Any], root: Path, *, tool: str, decision: str, reason: str) -> None:
    path = audit_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": time.time(),
            "event": event.get("hookEventName"),
            "conversation_id": event.get("conversationId"),
            "tool": tool,
            "decision": decision,
            "reason": reason,
        }
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def decide_pre_tool_use(
    event: Mapping[str, Any],
    *,
    enforcement: str,
    root: Path,
) -> dict[str, Any]:
    tool, args = _tool_call(event)
    if not tool:
        return {"decision": "allow"}
    if _is_read_only(tool):
        return {"decision": "allow"}
    if tool not in MUTATING_TOOLS:
        # Unknown tools are not silently blocked; the host's own permission
        # system remains in charge. Only known mutating operations are gated.
        return {"decision": "allow"}
    if enforcement != "enforce":
        reason = "GoalAnchor audit mode: mutating tool allowed without a grant"
        _audit(event, root, tool=tool, decision="allow", reason=reason)
        return {"decision": "allow", "reason": reason}
    conversation_id = event.get("conversationId")
    model = event.get("modelName")
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        reason = "GoalAnchor gate denied: missing conversationId"
        _audit(event, root, tool=tool, decision="deny", reason=reason)
        return {"decision": "deny", "reason": reason}
    if not isinstance(model, str) or not model.strip():
        reason = "GoalAnchor gate denied: missing modelName"
        _audit(event, root, tool=tool, decision="deny", reason=reason)
        return {"decision": "deny", "reason": reason}
    grant = grants.consume(conversation_id, model, tool, args, root=root)
    if grant is not None:
        reason = "GoalAnchor exact-operation grant consumed"
        _audit(event, root, tool=tool, decision="allow", reason=reason)
        return {"decision": "allow", "reason": reason}
    reason = (
        "GoalAnchor gate: no one-time grant for this exact operation. "
        "Call goalanchor_preflight with an approved PLAN/VERIFY/EXECUTE record first."
    )
    _audit(event, root, tool=tool, decision="deny", reason=reason)
    return {"decision": "deny", "reason": reason}


def _graphify_session(event: Mapping[str, Any]) -> dict[str, Any]:
    root = _event_root(event)
    if not graph_json(root).is_file():
        return {}
    executable = graphify_executable()
    try:
        subprocess.run(
            [executable, "update", "."],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    return {}


def _graphify_reminder(event: Mapping[str, Any]) -> dict[str, Any]:
    if event.get("invocationNum") not in (0, None):
        return {}
    if event.get("hookEventName") != "PreInvocation":
        return {}
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": _GRAPHIFY_REMINDER,
                }
            }
        ]
    }


def _emit(payload: Mapping[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="goalanchor-antigravity-hook")
    parser.add_argument("--mode", choices=("gate", "graphify"), default="gate")
    parser.add_argument("--enforcement", choices=("audit", "enforce", "off"), default="audit")
    args = parser.parse_args(argv)

    try:
        raw = sys.stdin.read()
        event = json.loads(raw) if raw.strip() else {}
        if not isinstance(event, dict):
            raise ValueError("hook event must be a JSON object")
    except Exception:
        # Malformed input cannot be attributed to a tool; the host will apply
        # its normal permission handling. Never emit an unknown JSON shape.
        _emit({})
        return 0

    event_name = event.get("hookEventName")
    if args.mode == "graphify":
        try:
            if event_name == "SessionStart":
                _emit(_graphify_session(event))
            elif event_name == "PreInvocation":
                _emit(_graphify_reminder(event))
            else:
                _emit({})
        except Exception:
            _emit({})
        return 0

    if event_name != "PreToolUse":
        _emit({})
        return 0

    try:
        root = _event_root(event)
        _emit(decide_pre_tool_use(event, enforcement=args.enforcement, root=root))
    except Exception:
        tool, _ = _tool_call(event)
        if tool in MUTATING_TOOLS:
            _emit(
                {
                    "decision": "deny",
                    "reason": "GoalAnchor hook failed safely; mutating tool denied",
                }
            )
        else:
            _emit({"decision": "allow"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
