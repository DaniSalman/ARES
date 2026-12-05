"""Unit tests for the SDK-backed Red engine (ADR-0014), all deterministic.

The model is always a fake/scripted `ModelClient` (injected `completion_fn` or a stub
`complete`), so there is no network and no `OPENAI_API_KEY`. The confirmer is injected
where a real one would need the live lab (the live path is the integration test / 6.2).
"""

import json

from ares.findings import ReplayIdentity, Verdict, VulnClass
from ares.red.engine import Objective, Target
from ares.red.model import ModelClient, ModelReply, ToolCall
from ares.red.sdk_engine import (
    LiteLlmSdkModel,
    SdkReActEngine,
    _emit_finding_body,
    _run_command_body,
)
from ares.tooling.runner import GuardedRunner

_ATTACK_ARGS = {"command": "echo probe", "target": "127.0.0.1"}


def _target() -> Target:
    return Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")


def _ids() -> list[ReplayIdentity]:
    return [
        ReplayIdentity(label="alice", header_value="Bearer tok_alice", owner_id="1"),
        ReplayIdentity(label="bob", header_value="Bearer tok_bob", owner_id="2"),
    ]


# --- 2.1 model adapter --------------------------------------------------------


def _fake_tool_completion(**kwargs):
    return {
        "choices": [
            {
                "message": {
                    "content": "probing",
                    "tool_calls": [
                        {
                            "function": {
                                "name": "run_command",
                                "arguments": json.dumps(_ATTACK_ARGS),
                            }
                        }
                    ],
                }
            }
        ]
    }


def test_adapter_maps_reply_to_tool_call() -> None:
    import asyncio

    model = LiteLlmSdkModel(ModelClient(completion_fn=_fake_tool_completion))
    resp = asyncio.run(model.get_response(system_instructions="sys", input="go", tools=[]))

    assert len(resp.output) == 1
    item = resp.output[0]
    assert item.type == "function_call"
    assert item.name == "run_command"
    assert json.loads(item.arguments)["target"] == "127.0.0.1"


def test_adapter_maps_text_reply_to_message() -> None:
    import asyncio

    model = LiteLlmSdkModel(ModelClient(completion_fn=lambda **k: {
        "choices": [{"message": {"content": "no tool", "tool_calls": []}}]
    }))
    resp = asyncio.run(model.get_response(system_instructions=None, input="go", tools=[]))

    assert len(resp.output) == 1
    assert resp.output[0].type == "message"


# --- 3.1 / 3.2 action bodies --------------------------------------------------


def test_run_command_in_scope_captures_output() -> None:
    out = _run_command_body(GuardedRunner(), "echo hello", "127.0.0.1")
    assert "[exit 0]" in out and "hello" in out


def test_run_command_out_of_scope_refused_no_spawn() -> None:
    out = _run_command_body(GuardedRunner(), "echo hello", "evil.example.com")
    assert out.startswith("REFUSED (out of scope)")


def test_emit_finding_confirmed_branch() -> None:
    collector = []
    out = _emit_finding_body(
        _target(), _ids(), lambda f, t: Verdict.CONFIRMED, collector,
        title="IDOR", reproduction_vector="GET /2 as alice",
        observed_side_effect="bob's doc", object_path="/api/documents/2",
        attacker="alice", victim="bob", compare_pointer="/document/owner_id",
    )
    assert out == "verdict=confirmed"
    assert len(collector) == 1
    assert collector[0].verdict is Verdict.CONFIRMED
    assert collector[0].poc is not None and collector[0].poc.replay is not None


def test_emit_finding_needs_validation_branch() -> None:
    collector = []
    out = _emit_finding_body(
        _target(), _ids(), lambda f, t: Verdict.NEEDS_VALIDATION, collector,
        title="IDOR", reproduction_vector="x", observed_side_effect="y",
        object_path="/api/documents/2", attacker="alice", victim="bob",
        compare_pointer="/document/owner_id",
    )
    assert out == "verdict=needs_validation"
    assert collector[0].verdict is Verdict.NEEDS_VALIDATION


# --- 4.1 bounded loop ---------------------------------------------------------


def _always_run_command(**kwargs):
    return {
        "choices": [
            {
                "message": {
                    "content": "probe",
                    "tool_calls": [
                        {"function": {"name": "run_command", "arguments": json.dumps(_ATTACK_ARGS)}}
                    ],
                }
            }
        ]
    }


def test_engine_stops_at_step_budget_without_confirming() -> None:
    engine = SdkReActEngine(ModelClient(completion_fn=_always_run_command))
    trace = engine.run(_target(), Objective(vuln_classes=(VulnClass.IDOR,), max_steps=3))
    assert not any(f.verdict is Verdict.CONFIRMED for f in trace.findings)


# --- 4.2 trajectory -----------------------------------------------------------


class _ScriptedClient:
    """A stub `ModelClient`: run a command, emit a finding, then stop."""

    def __init__(self) -> None:
        self.i = 0

    def complete(self, messages, tools) -> ModelReply:
        self.i += 1
        if self.i == 1:
            return ModelReply(text="probe", tool_call=ToolCall("run_command", dict(_ATTACK_ARGS)))
        if self.i == 2:
            return ModelReply(
                text="proving",
                tool_call=ToolCall(
                    "emit_finding",
                    {
                        "title": "IDOR",
                        "reproduction_vector": "x",
                        "observed_side_effect": "y",
                        "object_path": "/api/documents/2",
                        "attacker": "alice",
                        "victim": "bob",
                        "compare_pointer": "/document/owner_id",
                    },
                ),
            )
        return ModelReply(text="done", tool_call=None)


def test_engine_emits_one_trace_entry_per_step(tmp_path) -> None:
    trace_path = tmp_path / "trace.jsonl"
    engine = SdkReActEngine(
        _ScriptedClient(),
        identities=_ids(),
        confirmer=lambda f, t: Verdict.NEEDS_VALIDATION,  # no live lab in this unit test
        trace_path=trace_path,
    )
    trace = engine.run(_target(), Objective(vuln_classes=(VulnClass.IDOR,), max_steps=10))

    assert len(trace.findings) == 1
    lines = trace_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == len(trace.steps) == 2
