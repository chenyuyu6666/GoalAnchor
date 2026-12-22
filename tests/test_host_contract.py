from __future__ import annotations

import json

import pytest

from goalanchor.core import ContractValidationError
from goalanchor.host_contract import (
    binding_mode,
    capabilities,
    decision,
    decode_envelope,
    envelope,
    validate_host_binding,
)


def test_wire_version_and_unknown_semantics_fail_closed():
    assert decode_envelope(envelope("question", {"id": "Q1"})) == ("question", {"id": "Q1"})
    for raw in ('{"protocol":"v99","kind":"question","data":{}}',
                '{"protocol":"goalanchor.workflow.v1","kind":"question","data":{},"required":true}'):
        with pytest.raises(ContractValidationError):
            decode_envelope(raw)


@pytest.mark.parametrize("host", ["codex", "claude", "dsh", "zcode", "pi-desktop", "antigravity"])
def test_same_governance_and_honest_host_fallback(host):
    assert decision(host, has_baseline=True, has_evidence=True, review_passed=True,
                    authorized=False, execution_supported=True) == "WAIT_AUTHORIZATION"
    assert decision(host, has_baseline=True, has_evidence=True, review_passed=True,
                    authorized=True, execution_supported=False) == "UNAVAILABLE"
    assert capabilities(host)["native_enforcement"] != "VERIFIED"


def test_unknown_host_and_missing_prerequisites_never_allow():
    with pytest.raises(ContractValidationError):
        capabilities("invented")
    assert decision("codex", has_baseline=False, has_evidence=True, review_passed=True,
                    authorized=True, execution_supported=True) == "BLOCKED"


def test_t47_skill_only_never_inherits_app_server_enforcement():
    assert capabilities("codex")["native_enforcement"] == "ADVISORY"
    assert capabilities("codex", mode="app-server")["native_enforcement"] == "LIMITED"
    assert capabilities("dsh", mode="app-server")["native_enforcement"] == "UNAVAILABLE"
    assert capabilities("antigravity", mode="hooks")["native_enforcement"] == "LIMITED"


@pytest.mark.parametrize("host", ["workbuddy", "minimax", "stepcode"])
def test_lightweight_hosts_are_bindable_but_stay_advisory_by_default(host):
    assert capabilities(host)["native_enforcement"] == "ADVISORY"
    assert capabilities(host, mode="hooks")["native_enforcement"] in {"ADVISORY", "LIMITED"}


def test_only_hosts_with_a_real_gate_contract_reach_limited():
    assert capabilities("antigravity", mode="hooks")["native_enforcement"] == "LIMITED"
    assert capabilities("workbuddy", mode="hooks")["native_enforcement"] == "LIMITED"
    assert capabilities("minimax", mode="hooks")["native_enforcement"] == "LIMITED"
    assert capabilities("stepcode", mode="extension")["native_enforcement"] == "LIMITED"
    assert capabilities("dsh", mode="hooks")["native_enforcement"] == "ADVISORY"
    assert capabilities("claude", mode="hooks")["native_enforcement"] == "ADVISORY"
    assert capabilities("workbuddy", mode="app-server")["native_enforcement"] == "UNAVAILABLE"


def test_binding_mode_follows_the_gate_the_host_actually_runs():
    assert binding_mode("workbuddy", hook_enabled=False) == "skill-only"
    assert binding_mode("workbuddy", hook_enabled=True) == "hooks"
    assert binding_mode("stepcode", hook_enabled=True) == "extension"


def test_host_binding_is_validated_against_the_gate_mode():
    binding = json.dumps(
        {
            "host": "workbuddy",
            "user_agent": "workbuddy/5.13.2",
            "model": "unknown",
            "mode": "default",
            "hook_enabled": True,
            "hook_trust": "unknown",
        }
    )
    assert "workbuddy" in validate_host_binding(binding)
    with pytest.raises(ContractValidationError):
        validate_host_binding(binding.replace("workbuddy", "invented"))
