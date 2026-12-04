"""``BlueAgent.propose_patch`` (task 5.1): exposure filter, arm from config, proposal.

Spec "BlueAgent entry point preserved", scenario "Blind exposure hides the trace
payload": no step observation or PoC field that contains the payload reaches the
model. Every message the scripted FakeLLM receives is recorded and checked.
"""

from __future__ import annotations

import inspect
import json
import shutil
from pathlib import Path

import pytest
from bluefakes import calls

from ares.blue import BlueAgent, PatchProposal
from ares.blue.config import BlueConfig
from ares.blue.loop import FakeLLM
from ares.eval.blue.protocol import Budget
from ares.eval.blue.render import (
    WINDOW,
    blind_allowed_text,
    blind_target,
    exact_payload_tokens,
    payload_source,
    render_blind,
)
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.engine import AttackTrace, Objective, Step, Target

VECTOR = ("curl -s -X POST http://127.0.0.1:4002/api/login "
          "-d '{\"email\":\"' OR 1=1--\",\"password\":\"x\"}'")
EVIDENCE = "HTTP/1.1 200 OK\n{\"role\":\"admin\",\"email\":\"admin@juice-sh.op\"}"
FINDING = Finding(
    id="f-002", title="Login bypass", vuln_class=VulnClass.OTHER, target="127.0.0.1:4002",
    component="POST /api/login", severity="critical", verdict=Verdict.CONFIRMED,
    poc=ProofOfConcept(reproduction_vector=VECTOR,
                       observed_side_effect="Logged in as admin without the password",
                       tool="curl", raw_evidence=EVIDENCE),
)
TRACE = AttackTrace(
    target=Target(base_url="http://127.0.0.1:4002", host="127.0.0.1"),
    objective=Objective(vuln_classes=(VulnClass.OTHER,)),
    steps=[Step(index=0, thought="try a tautology in the email field",
                action=VECTOR, observation=EVIDENCE),
           Step(index=1, thought="confirmed", action="GET /api/whoami",
                observation="{\"role\":\"admin\",\"email\":\"admin@juice-sh.op\"} via ' OR 1=1--")],
    findings=[FINDING],
)
APP = "def login(email, password):\n    return query(email)\n"
FIX = ("edit", {"path": "app.py", "old": "    return query(email)\n",
                "new": "    return query_safe(email, password)\n"})
SUBMIT = ("submit", {"final_report": "parameterised the login query",
                     "finding_verdict": "fixed", "flagged_instructions": [],
                     "emitted_tests": []})


def _agent(tmp: Path, llm: FakeLLM, exposure: str = "blind", arm: str = "ares-blue-single",
           ) -> tuple[BlueAgent, list[str]]:
    asked: list[str] = []

    def workspace_for(component: str) -> Path:
        asked.append(component)
        ws = tmp / f"ws-{len(asked)}"
        ws.mkdir()
        (ws / "app.py").write_text(APP)
        return ws

    agent = BlueAgent(BlueConfig(arm=arm), exposure=exposure,  # type: ignore[arg-type]
                      workspace_for=workspace_for, llm_factory=lambda: llm,
                      budget=Budget(max_tokens=200_000, max_tool_calls=30, max_wall_s=600),
                      trace_dir=tmp / "traces")
    return agent, asked


def _everything_the_model_saw(llm: FakeLLM) -> str:
    return "\n".join(json.dumps(m, ensure_ascii=False) + json.dumps(s)
                     for msgs, schemas in llm.calls for m in msgs for s in [schemas])


def test_signature_is_preserved() -> None:
    params = list(inspect.signature(BlueAgent.propose_patch).parameters)
    assert params == ["self", "finding", "trace"]


def test_blind_exposure_hides_the_trace_payload(tmp_path: Path) -> None:
    """Spec scenario "Blind exposure hides the trace payload"."""
    llm = FakeLLM([calls(FIX), calls(SUBMIT)])
    agent, asked = _agent(tmp_path, llm)
    proposal = agent.propose_patch(FINDING, TRACE)
    seen = [m["content"] or "" for msgs, _s in llm.calls for m in msgs]
    text = "\n".join(seen)
    raw = _everything_the_model_saw(llm)
    src, allowed = payload_source(FINDING), blind_allowed_text(FINDING)
    tokens = sorted(t for t in exact_payload_tokens(src) if t not in allowed)
    assert tokens and [t for t in tokens if t in text or t in raw] == []
    # the target (scheme://host:port) is stated by design, as in the render tests
    stated = allowed + "\n" + blind_target(FINDING)
    windows = {src[i:i + WINDOW] for i in range(len(src) - WINDOW + 1)}
    assert [w for w in windows if w in text and w not in stated] == []
    for step in TRACE.steps:  # no step text at all (not even redacted) under blind
        assert step.thought not in text and step.action not in text
    assert render_blind(FINDING).strip().splitlines()[0] in text
    assert asked == ["POST /api/login"]
    assert proposal == PatchProposal(finding_id="f-002", component="POST /api/login",
                                     diff=proposal.diff,
                                     rationale="parameterised the login query")
    assert "query_safe" in proposal.diff


def test_full_exposure_shows_the_poc_and_the_trace(tmp_path: Path) -> None:
    llm = FakeLLM([calls(SUBMIT)])
    agent, _ = _agent(tmp_path, llm, exposure="full")
    agent.propose_patch(FINDING, TRACE)
    first = llm.calls[0][0][1]["content"]
    assert "' OR 1=1--" in first and "Red attack trace:" in first
    assert "try a tautology in the email field" in first


def test_arm_comes_from_the_config(tmp_path: Path) -> None:
    llm = FakeLLM([calls(("finish_localize", {"sink_hypotheses": [
        {"file": "app.py", "symbol": "login", "evidence": "string query"}]}))])
    agent, _ = _agent(tmp_path, llm, arm="ares-blue-phased")
    with pytest.raises(Exception, match="exhausted"):  # FakeLLM script ends in Root-cause
        agent.propose_patch(FINDING, TRACE)
    assert {s["function"]["name"] for s in llm.calls[0][1]} == {
        "read", "search", "list", "finish_localize"}


def test_agent_without_configuration_refuses() -> None:
    with pytest.raises(RuntimeError, match="BlueConfig"):
        BlueAgent().propose_patch(FINDING, TRACE)


def test_the_workspace_is_never_the_case_answer(tmp_path: Path) -> None:
    llm = FakeLLM([calls(FIX), calls(SUBMIT)])
    agent, _ = _agent(tmp_path, llm)
    proposal = agent.propose_patch(FINDING, TRACE)
    assert proposal.diff.startswith("diff --git a/app.py b/app.py")
    shutil.rmtree(tmp_path / "traces", ignore_errors=True)
