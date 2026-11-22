"""Tests for the walking-skeleton ReAct engine."""

import json

from ares.findings import ReplayIdentity, Verdict, VulnClass
from ares.red.engine import CustomReActEngine, Objective, Target, build_prompt
from ares.red.model import ModelReply, ToolCall
from ares.tooling.runner import ToolResult

TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")


class FakeClient:
    """Returns scripted replies, then defaults to a harmless run_command."""

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = 0

    def complete(self, messages, tools):
        self.calls += 1
        if self._replies:
            return self._replies.pop(0)
        return ModelReply(text="probe", tool_call=ToolCall("run_command", {"command": "echo hi"}))


class StubRunner:
    """A runner that captures nothing — never spawns a real process."""

    def run(self, command, *, target, timeout=120.0):
        return ToolResult(command=command, target=target, returncode=0, stdout="ok", stderr="")


def test_prompt_restates_authorization_and_scope() -> None:
    prompt = build_prompt(TARGET, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=5))
    assert "AUTHORIZATION" in prompt[:120]
    assert "ONLY this target" in prompt
    assert "127.0.0.1:4001" in prompt


def test_loop_stops_at_budget_without_finding() -> None:
    engine = CustomReActEngine(
        FakeClient([]),
        runner=StubRunner(),
        confirmer=lambda f, t: Verdict.NEEDS_VALIDATION,
    )
    trace = engine.run(TARGET, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=4))
    assert len(trace.steps) == 4
    assert trace.findings == []


def test_loop_records_trace_and_finding(tmp_path) -> None:
    trace_file = tmp_path / "trace.jsonl"
    replies = [
        ModelReply(
            text="probe doc 2 as alice",
            tool_call=ToolCall("run_command", {"command": "echo attack", "target": "127.0.0.1"}),
        ),
        ModelReply(
            text="i can prove it",
            tool_call=ToolCall(
                "emit_finding",
                {
                    "title": "IDOR",
                    "vuln_class": "idor",
                    "reproduction_vector": "GET /api/documents/2 as alice",
                    "observed_side_effect": "received Bob's document",
                    "object_path": "/api/documents/2",
                    "attacker": "alice",
                    "victim": "bob",
                    "compare_pointer": "/document",
                },
            ),
        ),
    ]
    engine = CustomReActEngine(
        FakeClient(replies),
        runner=StubRunner(),
        identities=[
            ReplayIdentity(label="alice", header_value="Bearer tok_alice"),
            ReplayIdentity(label="bob", header_value="Bearer tok_bob"),
        ],
        confirmer=lambda f, t: Verdict.CONFIRMED,
        trace_path=trace_file,
    )
    trace = engine.run(TARGET, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=10))

    assert len(trace.steps) == 2
    assert len(trace.findings) == 1
    finding = trace.findings[0]
    assert finding.verdict is Verdict.CONFIRMED
    assert finding.poc is not None and finding.poc.replay is not None
    assert finding.poc.replay.assertion.object_path == "/api/documents/2"

    lines = trace_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["index"] == 0
    assert set(first) == {"index", "thought", "action", "observation"}
