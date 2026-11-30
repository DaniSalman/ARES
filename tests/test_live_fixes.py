"""Regression tests for behaviours the first real-model run (DeepSeek V4 Pro) surfaced.

Each of these was missing until a live *reasoning* model drove the loop end-to-end; the
scripted tests hid all four. All deterministic — no network, no key, no lab. See the
adopt-sdk-red-loop change and docs/decisions/0014.
"""

import asyncio
import json

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import _resolve_identity, replay
from ares.red.engine import Objective, Target
from ares.red.model import ModelClient, ModelReply
from ares.red.sdk_engine import LiteLlmSdkModel, SdkReActEngine, _input_to_messages

_TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")
_IDS = [
    ReplayIdentity(label="alice", header_value="Bearer tok_alice"),
    ReplayIdentity(label="bob", header_value="Bearer tok_bob"),
]


def _completion(content, *, tool=None, args=None, reasoning=None):
    """Build a raw chat-completion dict the ModelClient seam can parse."""
    msg = {"content": content}
    if reasoning is not None:
        msg["reasoning_content"] = reasoning
    if tool is not None:
        msg["tool_calls"] = [{"function": {"name": tool, "arguments": json.dumps(args or {})}}]
    return {"choices": [{"message": msg}]}


# --- 1. Thinking-model reasoning_content round-trip ---------------------------


def test_model_reply_carries_reasoning_content():
    def fake(**kwargs):
        return _completion("answer", tool="run_command", reasoning="step-by-step thinking")

    reply = ModelClient(completion_fn=fake).complete([], [])
    assert reply.reasoning_content == "step-by-step thinking"
    assert reply.tool_call is not None


def test_reasoning_replayed_on_assistant_message():
    reasoning = {"call_1": "because the object id is guessable"}
    fn_call = {
        "type": "function_call", "call_id": "call_1", "name": "run_command", "arguments": "{}"
    }
    msgs = _input_to_messages("sys", [fn_call], reasoning)
    assistant = next(m for m in msgs if m.get("role") == "assistant")
    assert assistant["reasoning_content"] == "because the object id is guessable"


def test_adapter_stashes_reasoning_keyed_by_call_id():
    def fake(**kwargs):
        return _completion(
            "probing",
            tool="run_command",
            args={"command": "x", "target": "127.0.0.1"},
            reasoning="CoT here",
        )

    model = LiteLlmSdkModel(ModelClient(completion_fn=fake))
    asyncio.run(model.get_response(system_instructions="s", input="go", tools=[]))
    assert model._reasoning.get("call_1") == "CoT here"


# --- 2. Trajectory preserved when the step budget is exhausted ----------------


def _always_run(**kwargs):
    return _completion("p", tool="run_command", args={"command": "echo p", "target": "127.0.0.1"})


def test_trajectory_survives_budget_exhaustion():
    engine = SdkReActEngine(ModelClient(completion_fn=_always_run))
    trace = engine.run(_TARGET, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=4))
    assert len(trace.steps) >= 1  # steps were NOT thrown away on MaxTurnsExceeded
    assert all(s.observation for s in trace.steps)  # each recorded its observation
    assert not trace.findings


# --- 3. Objective.briefing reaches the agent ----------------------------------


class _CaptureClient:
    def __init__(self):
        self.messages = None

    def complete(self, messages, tools):
        self.messages = messages
        return ModelReply(text="stop", tool_call=None)


def test_briefing_reaches_the_model_input():
    client = _CaptureClient()
    SdkReActEngine(client).run(
        _TARGET,
        Objective(vuln_classes=(VulnClass.IDOR,), max_steps=2, briefing="HINT /api/documents/<id>"),
    )
    assert "HINT /api/documents/<id>" in json.dumps(client.messages)


# --- 4. Confirmer resolves verbose identity references ------------------------


def test_resolve_identity_accepts_verbose_references():
    assert _resolve_identity("alice", _IDS).label == "alice"
    assert _resolve_identity("alice@acme.test (Bearer tok_alice)", _IDS).label == "alice"
    assert _resolve_identity("bob@globex.test (Bearer tok_bob)", _IDS).label == "bob"
    assert _resolve_identity("nobody", _IDS) is None


def test_replay_confirms_with_verbose_identity_labels():
    plan = ReplayPlan(
        base_url="http://127.0.0.1:4001",
        identities=_IDS,
        assertion=CrossIdentityAssertion(
            object_path="/api/documents/2",
            attacker="alice@acme.test (Bearer tok_alice)",  # the shape DeepSeek emitted
            victim="bob@globex.test (Bearer tok_bob)",
            compare_pointer="/document",
        ),
    )
    poc = ProofOfConcept(reproduction_vector="x", observed_side_effect="y", replay=plan)
    leaked = {"document": {"id": 2, "body": "CONFIDENTIAL"}}
    # Both AUTHENTICATED identities fetch the victim's object (the IDOR leak); an unauthenticated
    # request (identity is None) is denied, so the resource is protected => a real IDOR holds.
    denied = {"document": None}
    assert (
        replay(poc, _TARGET, http_get=lambda path, identity: leaked if identity else denied)
        is True
    )
    # And a confirmed Finding can carry it (the schema validator still holds).
    finding = Finding(
        id="F-X",
        title="idor",
        vuln_class=VulnClass.IDOR,
        target=_TARGET.base_url,
        verdict=Verdict.CONFIRMED,
        poc=poc,
    )
    assert finding.verdict is Verdict.CONFIRMED
