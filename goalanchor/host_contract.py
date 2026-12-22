"""Versioned host-neutral wire format and advisory capability descriptions.

The pure decision helper never issues a grant or dispatches an operation. Durable
execution requires Workflow's signed events and transactional checks.
"""
from __future__ import annotations

from typing import Any

from .core import ContractValidationError
from .workflow_protocol import canonical, shape, strict_loads, text

PROTOCOL = "goalanchor.workflow.v1"
# The hosts GoalAnchor can bind a session to.  The set is closed on purpose:
# an unknown host must fail instead of silently degrading to "advisory".
_HOSTS = {
    "codex",
    "claude",
    "dsh",
    "zcode",
    "pi-desktop",
    "antigravity",
    "workbuddy",
    "minimax",
    "stepcode",
}
#: Hosts that expose a PreToolUse hook contract GoalAnchor can register.
_HOOK_HOSTS = {"antigravity", "workbuddy", "minimax"}
#: Hosts whose gate is a code extension that can refuse a tool call.
_EXTENSION_HOSTS = {"stepcode"}


def binding_mode(host: str, *, hook_enabled: bool) -> str:
    """Return the enforcement mode a host binding actually runs in.

    A binding that reports ``hook_enabled`` runs with the host's own gate, so
    it must be validated against that contract instead of the skill-only one.
    """

    if not hook_enabled:
        return "skill-only"
    if host in _EXTENSION_HOSTS:
        return "extension"
    return "hooks"


def validate_host_binding(raw: str) -> str:
    facts = strict_loads(raw)
    shape(facts, {"host", "user_agent", "model", "mode", "hook_enabled", "hook_trust"})
    for name in ("user_agent", "model", "mode", "hook_trust"):
        text(facts[name], name)
    if type(facts["hook_enabled"]) is not bool:
        raise ContractValidationError("Host binding hook_enabled must be boolean")
    # Validate the host first: capabilities() rejects an unknown or malformed
    # host name, so the mode may only be derived from a known host.
    capabilities(facts["host"])
    capabilities(facts["host"], mode=binding_mode(facts["host"], hook_enabled=facts["hook_enabled"]))
    return canonical(facts)


def envelope(kind: str, data: dict[str, Any]) -> str:
    text(kind, "kind")
    if not isinstance(data, dict):
        raise ContractValidationError("Envelope data must be an object")
    return canonical({"protocol": PROTOCOL, "kind": kind, "data": data})


def decode_envelope(raw: str) -> tuple[str, dict[str, Any]]:
    value = strict_loads(raw)
    shape(value, {"protocol", "kind", "data"})
    if value["protocol"] != PROTOCOL:
        raise ContractValidationError("Unsupported workflow protocol")
    text(value["kind"], "kind")
    if not isinstance(value["data"], dict):
        raise ContractValidationError("Envelope data must be an object")
    return value["kind"], value["data"]


def capabilities(host: str, *, mode: str = "skill-only") -> dict[str, Any]:
    if not isinstance(host, str) or host not in _HOSTS:
        raise ContractValidationError("Unsupported host")
    if mode not in ("skill-only", "mcp-only", "app-server", "hooks", "extension"):
        raise ContractValidationError("Unsupported host mode")
    if mode == "app-server":
        enforcement = "LIMITED" if host == "codex" else "UNAVAILABLE"
    elif mode == "hooks":
        enforcement = "LIMITED" if host in _HOOK_HOSTS else "ADVISORY"
    elif mode == "extension":
        enforcement = "LIMITED" if host in _EXTENSION_HOSTS else "ADVISORY"
    else:
        enforcement = "ADVISORY"
    return {"host": host, "mode": mode, "protocol": PROTOCOL, "core_contract": "SUPPORTED",
            "native_enforcement": enforcement,
            "question_fallback": "trusted-controller-text",
            "automatic_approval": False,
            "file_change_approval": "UNAVAILABLE",
            "note": "Installation or transport support does not establish native execution enforcement."}


def decision(host: str, *, has_baseline: bool, has_evidence: bool, review_passed: bool,
             authorized: bool, execution_supported: bool) -> str:
    capabilities(host)
    values = (has_baseline, has_evidence, review_passed, authorized, execution_supported)
    if any(type(value) is not bool for value in values):
        raise ContractValidationError("Decision inputs must be booleans")
    if not all((has_baseline, has_evidence, review_passed)):
        return "BLOCKED"
    if not authorized:
        return "WAIT_AUTHORIZATION"
    return "ELIGIBLE_FOR_RUNTIME_CHECK" if execution_supported else "UNAVAILABLE"
