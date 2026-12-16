"""MCP server contract tests: handshake, tool surface, gate results, boundaries."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from goalanchor._antigravity import grants
from goalanchor._version import __version__
from goalanchor.mcp_server import GATES, LATEST_PROTOCOL, PROTOCOL_VERSIONS, handle, serve

CLOSURE_RECORD = {
    "closure": {
        "requested_level": "Root Fix",
        "evidence_refs": ["<workspace>/Doc/03_验证与测试/audit/pi-desktop-runtime-20261114.json"],
        "containment_scope": "PI-Desktop 0.22.0 guard runtime",
        "root_cause_proven": True,
        "fix_change_ref": "PR #38-#42",
        "build_success": True,
        "test_object": "Guard runtime gate",
    }
}
OVERCLAIMED = {"closure": {"requested_level": "Product Closure", "evidence_refs": ["x"],
                           "root_cause_proven": True, "build_success": True}}


def _request(method: str, params: object = None, request_id: int = 1) -> dict:
    message: dict = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def test_initialize_negotiates_a_supported_version() -> None:
    for offered in (None, *PROTOCOL_VERSIONS, "1999-01-01"):
        response = handle(_request("initialize", {"protocolVersion": offered}))
        assert response is not None
        result = response["result"]
        assert result["protocolVersion"] in PROTOCOL_VERSIONS
        assert result["serverInfo"]["name"] == "goalanchor"
        assert result["serverInfo"]["version"] == __version__
        assert result["capabilities"]["tools"]["listChanged"] is False
    assert handle(_request("initialize", {}))["result"]["protocolVersion"] == LATEST_PROTOCOL


def test_notifications_get_no_response() -> None:
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_tools_list_exposes_gate_capabilities_and_preflight() -> None:
    tools = handle(_request("tools/list"))["result"]["tools"]
    names = [tool["name"] for tool in tools]
    assert names == ["goalanchor_gate", "goalanchor_preflight", "goalanchor_capabilities"]
    gate_schema = next(tool for tool in tools if tool["name"] == "goalanchor_gate")["inputSchema"]
    assert gate_schema["required"] == ["phase", "record"]
    assert set(gate_schema["properties"]["phase"]["enum"]) == set(GATES)
    preflight = next(tool for tool in tools if tool["name"] == "goalanchor_preflight")
    assert preflight["inputSchema"]["required"] == ["record"]


def test_gate_tool_passes_a_complete_root_fix_record() -> None:
    response = handle(_request("tools/call", {"name": "goalanchor_gate",
                                             "arguments": {"phase": "closure",
                                                           "record": CLOSURE_RECORD}}))
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["passed"] is True
    assert payload["gate_id"] == "CLOSURE"
    assert response["result"]["isError"] is False


def test_gate_tool_fails_closed_on_an_overclaimed_level() -> None:
    response = handle(_request("tools/call", {"name": "goalanchor_gate",
                                             "arguments": {"phase": "closure",
                                                           "record": OVERCLAIMED}}))
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["passed"] is False
    assert payload["findings"][0]["code"] == "ARTIFACT_MANIFEST_REQUIRED"
    assert payload["recommended_level"] == "Build Success"


def test_gate_tool_rejects_unknown_phase_and_bad_arguments_as_tool_errors() -> None:
    unknown = handle(_request("tools/call", {"name": "goalanchor_gate",
                                            "arguments": {"phase": "nope", "record": {}}}))
    assert unknown["result"]["isError"] is True
    assert "unsupported gate phase" in unknown["result"]["content"][0]["text"]
    missing = handle(_request("tools/call", {"name": "goalanchor_gate", "arguments": {}}))
    assert missing["result"]["isError"] is True
    not_object = handle(_request("tools/call", {"name": "goalanchor_gate",
                                               "arguments": {"phase": "closure", "record": []}}))
    assert not_object["result"]["isError"] is True


def test_capabilities_tool_states_the_honest_boundary() -> None:
    response = handle(_request("tools/call", {"name": "goalanchor_capabilities",
                                             "arguments": {}}))
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["server"] == "goalanchor"
    assert payload["version"] == __version__
    assert payload["boundaries"]["execution_grant"] is False
    assert payload["boundaries"]["tool_interception"] is False
    assert payload["boundaries"]["model_review"] is False
    assert payload["boundaries"]["preflight_host_grants"] is True


def test_preflight_rejects_malformed_record() -> None:
    malformed = handle(_request("tools/call", {"name": "goalanchor_preflight",
                                              "arguments": {"record": {}}}))
    assert malformed["result"]["isError"] is True
    wrong_type = handle(_request("tools/call", {"name": "goalanchor_preflight",
                                               "arguments": {"conversation_id": 1, "record": {}}}))
    assert wrong_type["result"]["isError"] is True


def test_preflight_issues_and_hook_consumes_exact_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GOALANCHOR_ANTIGRAVITY_GRANTS", str(tmp_path / "grants.sqlite3"))
    record = {
        "contract": {
            "task_objective": "修复登录超时并交付",
            "constraints": ["保留 API"],
            "acceptance_criteria": ["登录回归通过"],
            "current_blocking_uncertainty": None,
            "stage": "PLAN",
            "deliverables": ["修复与测试"],
        },
        "work_items": [{
            "item_id": "W1", "issue": "登录超时", "input_evidence": ["E1"],
            "action": "修改超时", "expected_decision_impact": "完成回归",
            "exit_criterion": "登录回归通过", "expected_result": "登录成功",
            "decision_link": "交付修复",
            "assumptions": [], "assumptions_verified": False, "unverified_patch_refs": [],
        }],
        "structure_review": {},
        "verify": {
            "verification_object": "登录修复", "decision_significance": "决定是否交付",
            "exit_criterion": "固定回归用例全部通过", "observable": True, "finite": True,
        },
        "execute": {
            "plan_state": "VERIFY", "verify_passed": True, "constraints_acknowledged": True,
            "change_scope": "登录超时", "recovery_path": "恢复原修改",
        },
        "operations": [{"tool": "run_command", "input": {"CommandLine": "echo ENFORCE_TEST"}}],
    }
    response = handle(_request("tools/call", {"name": "goalanchor_preflight", "arguments": {
        "conversation_id": "conv-1", "model": "model-1", "record": record,
    }}))
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["passed"] is True
    assert len(payload["grants"]) == 1
    consumed = grants.consume("conv-1", "model-1", "run_command", {"CommandLine": "echo ENFORCE_TEST"})
    assert consumed is not None
    assert grants.consume("conv-1", "model-1", "run_command", {"CommandLine": "echo ENFORCE_TEST"}) is None

    wildcard = handle(_request("tools/call", {"name": "goalanchor_preflight",
                                             "arguments": {"record": record}}))
    wildcard_payload = json.loads(wildcard["result"]["content"][0]["text"])
    assert wildcard_payload["passed"] is True
    assert grants.consume(
        "conv-2", "model-2", "run_command", {"CommandLine": "echo ENFORCE_TEST"}
    ) is not None


def test_unknown_method_and_malformed_messages_are_reported() -> None:
    assert handle(_request("tools/nope"))["error"]["code"] == -32601
    assert handle({"jsonrpc": "2.0", "id": 1})["error"]["code"] == -32601
    assert handle("not an object")["error"]["code"] == -32600


def test_serve_round_trips_ndjson_and_survives_bad_lines() -> None:
    lines = [
        json.dumps(_request("initialize", {"protocolVersion": "2025-06-18"}, 1)),
        "{not json",
        json.dumps(_request("tools/list", None, 2)),
        "",
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps(_request("ping", None, 3)),
    ]
    out = io.StringIO()
    assert serve(io.StringIO("\n".join(lines) + "\n"), out) == 0
    responses = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [item["id"] for item in responses] == [1, None, 2, 3]
    assert responses[1]["error"]["code"] == -32700
    assert responses[3]["result"] == {}
