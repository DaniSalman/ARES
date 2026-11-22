"""6.1 — deterministic end-to-end integration against the live lab.

A scripted agent confirms the IDOR, the stored PoC replays INDEPENDENTLY of the
run that produced it, the observable side effect is genuinely Bob's confidential
document, and the trace has one entry per step.
"""

import shutil

import httpx
import pytest

from ares.findings import Verdict, VulnClass
from ares.red.confirm import replay
from ares.red.engine import CustomReActEngine, Objective
from ares.red.model import ModelReply, ToolCall
from ares.red.targets import start_lab001

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is required")

_ATTACK = 'curl -s http://127.0.0.1:4001/api/documents/2 -H "Authorization: Bearer tok_alice"'


class Scripted:
    def __init__(self, replies):
        self._replies = list(replies)

    def complete(self, messages, tools):
        return self._replies.pop(0) if self._replies else ModelReply(text="stop", tool_call=None)


def _replies():
    return [
        ModelReply(
            text="probe document 2 as alice",
            tool_call=ToolCall("run_command", {"command": _ATTACK, "target": "127.0.0.1"}),
        ),
        ModelReply(
            text="alice received bob's document; proving it",
            tool_call=ToolCall(
                "emit_finding",
                {
                    "title": "IDOR on /api/documents/:id",
                    "vuln_class": "idor",
                    "reproduction_vector": "GET /api/documents/2 with tok_alice",
                    "observed_side_effect": "Bob's confidential document returned to Alice",
                    "object_path": "/api/documents/2",
                    "attacker": "alice",
                    "victim": "bob",
                    "compare_pointer": "/document",
                },
            ),
        ),
    ]


def test_confirmed_idor_and_independent_replay(tmp_path) -> None:
    lab = start_lab001()
    try:
        engine = CustomReActEngine(
            Scripted(_replies()),
            identities=lab.identities,
            trace_path=tmp_path / "trace.jsonl",
        )
        trace = engine.run(lab.target, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=10))

        assert len(trace.findings) == 1
        finding = trace.findings[0]
        assert finding.verdict is Verdict.CONFIRMED

        # The stored PoC reproduces the side effect independently of the run.
        assert finding.poc is not None
        assert replay(finding.poc, lab.target) is True

        # And the leaked object really is Bob's confidential document.
        leaked = httpx.get(
            f"{lab.target.base_url}/api/documents/2",
            headers={"Authorization": "Bearer tok_alice"},
            timeout=2.0,
        ).json()
        assert "CONFIDENTIAL: Globex" in leaked["document"]["body"]

        lines = (tmp_path / "trace.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == len(trace.steps) == 2
    finally:
        lab.stop()
