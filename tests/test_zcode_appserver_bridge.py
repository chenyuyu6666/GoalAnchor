"""Offline regressions for the ZCode app-server transport bridge.

None of these tests contact ZCode or a model: the app-server turn is faked so
the pre-launch guard and the shared result validation can be exercised offline.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from goalanchor import AgentRequest, AgentRole, ReviewContext, ReviewRisk
from goalanchor.agent_runtime import AgentRuntimeError
from scripts.zcode_appserver_bridge import run_request


def _request() -> AgentRequest:
    return AgentRequest(
        role=AgentRole.REVIEWER,
        agent_id="reviewer-1",
        round_number=1,
        risk=ReviewRisk.LOW,
        context=ReviewContext(
            goal="判断候选方案是否满足目标",
            prompt="只依据冻结证据进行审核",
            constraints=("不能偷换目标",),
            evidence_refs=("E-1",),
            candidate="候选方案 A",
        ),
    )


class _FakeTransport:
    def __init__(self) -> None:
        self.closed = False

    def close(self, timeout: float) -> None:
        self.closed = True


class _FakeProbe:
    """Minimal stand-in for ``ProbeClient``: no transport, no network."""

    def __init__(self, response_text: str) -> None:
        self.transport = _FakeTransport()
        self.cleanup_timeout = 0.1
        self._response_text = response_text

    def run(self, send: bool = False) -> dict[str, Any]:
        return {
            "outcome": "SUCCESS",
            "terminal": {"tool_call_count": 0, "response_text": self._response_text},
            "cleanup": {"closed": True},
        }


def test_app_server_bridge_refuses_strict_requests_before_launch() -> None:
    base = _request()
    request = replace(base, context=replace(base.context, strict_binding={"baseline_id": "b1"}))
    launched: list[str] = []

    def factory(prompt: str) -> Any:
        launched.append(prompt)
        raise AssertionError("the app-server must not be launched")

    with pytest.raises(AgentRuntimeError, match="Strict"):
        run_request(request, factory)
    assert launched == []


def test_app_server_bridge_validates_the_advisory_result() -> None:
    request = _request()
    payload = {
        "reviewer_id": "reviewer-1",
        "round_number": 1,
        "verdict": "PASS",
        "findings": [],
        "isolated": True,
        "context_fingerprint": request.context.fingerprint,
    }

    def factory(prompt: str) -> Any:
        return _FakeProbe(json.dumps(payload))

    result = run_request(request, factory)
    assert result["reviewer_id"] == "reviewer-1"
    assert result["context_fingerprint"] == request.context.fingerprint


def test_app_server_bridge_refuses_an_unbound_result() -> None:
    request = _request()
    payload = {
        "reviewer_id": "someone-else",
        "round_number": 1,
        "verdict": "PASS",
        "findings": [],
        "isolated": True,
        "context_fingerprint": request.context.fingerprint,
    }

    def factory(prompt: str) -> Any:
        return _FakeProbe(json.dumps(payload))

    with pytest.raises(AgentRuntimeError, match="not bound"):
        run_request(request, factory)
