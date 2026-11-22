"""End-to-end CLI test: `ares run-red --target lab001` against a scripted model.

The model decisions are scripted (deterministic), but the confirmer runs for real
against the live lab, so a `confirmed` verdict here is a genuine executed proof.
"""

import json
import shutil

import pytest

import ares.cli as cli
from ares.red.model import ModelReply, ToolCall

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is required")

_ATTACK = 'curl -s http://127.0.0.1:4001/api/documents/2 -H "Authorization: Bearer tok_alice"'


class ScriptedClient:
    def __init__(self, replies):
        self._replies = list(replies)

    def complete(self, messages, tools):
        if self._replies:
            return self._replies.pop(0)
        return ModelReply(text="stop", tool_call=None)


def _scripted() -> ScriptedClient:
    return ScriptedClient(
        [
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
    )


def test_run_red_end_to_end(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_build_client", _scripted)
    trace = tmp_path / "trace.jsonl"
    out = tmp_path / "findings.json"

    rc = cli.main(["run-red", "--target", "lab001", "--trace", str(trace), "--out", str(out)])

    assert rc == 0
    assert trace.exists() and out.exists()
    findings = json.loads(out.read_text(encoding="utf-8"))
    assert len(findings) == 1
    assert findings[0]["verdict"] == "confirmed"
    assert len(trace.read_text(encoding="utf-8").strip().splitlines()) == 2
