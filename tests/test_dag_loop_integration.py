"""Deterministic end-to-end test of the DAG-backed Red loop (wire-red-dag-loop / ADR-0015).

No network, no live lab, no key: the model is scripted, the confirmer is faked, the target is
a stub, and the graph is a temp SQLite file. One probe -> observed fact -> confirmed finding
cycle exercises G1 (back edge), G2 (precondition), G3a (persist to the graph) and G3b (the
model's context comes from the digest) together.
"""

import json
from subprocess import CompletedProcess

import pytest

from ares.findings import Verdict, VulnClass
from ares.red.engine import Objective, Target
from ares.red.graph import Store, UngroundedIntent
from ares.red.graph.types import EdgeRelation, NodeKind
from ares.red.model import ModelReply, ToolCall
from ares.red.sdk_engine import SdkReActEngine
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner

_TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")
_EMIT = {
    "title": "IDOR on /api/documents/:id",
    "vuln_class": "idor",
    "reproduction_vector": "GET /api/documents/2 as alice",
    "observed_side_effect": "bob's document returned to alice",
    "object_path": "/api/documents/2",
    "attacker": "alice",
    "victim": "bob",
    "compare_pointer": "/document",
}


class _ScriptedCapturing:
    """Scripts replies (probe, prove, stop) and captures the messages handed to each turn."""

    def __init__(self) -> None:
        self.seen: list = []
        self._i = 0

    def complete(self, messages, tools):  # noqa: ARG002 - fake ignores tool schemas
        self.seen.append(messages)
        self._i += 1
        if self._i == 1:
            return ModelReply(
                text="probe doc 2",
                tool_call=ToolCall(
                    "run_command",
                    {
                        # The stub returns text only. Its URL is a reference, not contact.
                        "command": "echo leaked-doc-2 http://127.0.0.1:4001/api/documents/2",
                        "target": "127.0.0.1",
                    },
                ),
            )
        if self._i == 2:
            return ModelReply(text="proving", tool_call=ToolCall("emit_finding", dict(_EMIT)))
        return ModelReply(text="done", tool_call=None)


def test_dag_loop_end_to_end(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "ares.tooling.runner.subprocess.run",
        lambda command, **kwargs: CompletedProcess(command, 0, "leaked-doc-2", ""),
    )
    client = _ScriptedCapturing()
    graph = tmp_path / "run.db"
    engine = SdkReActEngine(
        client,
        confirmer=lambda f, t: Verdict.CONFIRMED,  # no live lab; the verdict is faked
        graph_path=str(graph),
        trace_path=tmp_path / "trace.jsonl",
    )
    trace = engine.run(_TARGET, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=10))

    # One finding, confirmed ONLY because the confirmer said so (rule #2 holds).
    assert len(trace.findings) == 1
    assert trace.findings[0].verdict is Verdict.CONFIRMED

    # G3b: by turn 2 the model's context carried the graph digest + the observed fact,
    # not the raw transcript.
    turn2 = json.dumps(client.seen[1])
    assert "KNOWLEDGE-GRAPH DIGEST" in turn2
    assert "leaked-doc-2" in turn2

    # G3a + G1 + G2: inspect the persisted graph.
    with Store(str(graph)) as store:
        tid = next(
            r[0] for r in store._conn.execute("SELECT DISTINCT task_id FROM exploration_nodes")
        )
        facts = store.nodes_by_kind(tid, NodeKind.FACT)
        intents = store.nodes_by_kind(tid, NodeKind.INTENT)
        findings = store.nodes_by_kind(tid, NodeKind.FINDING)

        assert any(f["state"] == "origin" for f in facts)  # the seeded grounding fact
        assert any("leaked-doc-2" in (f["evidence"] or "") for f in facts)  # observed fact
        assert intents and all(i["state"] == "done" for i in intents)  # probe ran + concluded
        assert len(findings) == 1 and findings[0]["verdict"] == "confirmed"

        # G1 back edge: the observed fact was produced by the probe intent.
        produced = store.neighbors(intents[0]["id"], EdgeRelation.PRODUCES, direction="out")
        assert produced and produced[0]["kind"] == "fact"

        # G2: an ungrounded intent is still refused authorization.
        bare = store.add_node(tid, NodeKind.INTENT, state="open")
        with pytest.raises(UngroundedIntent):
            store.set_state(bare, "running")

        # The ARTEX asset layer keeps the reference without claiming tested coverage.
        asset_types = {
            r[0] for r in store._conn.execute("SELECT type FROM assets").fetchall()
        }
        assert "endpoint" in asset_types
        endpoint = store._conn.execute(
            "SELECT id FROM assets WHERE type = 'endpoint'"
        ).fetchone()
        # Tier 3 (ADR-0018): the CONFIRMED finding anchors its endpoint (effect-verified),
        # even though the run_command URL itself was only a Tier-1 mention.
        anchored = store.nodes_for_asset(endpoint["id"])
        assert anchored and anchored[0]["kind"] == "finding"

        cov = store.coverage(tid)
        assert cov["mentioned"] >= 1
        assert cov["by_type"]["endpoint"]["effect_verified"] == 1
        assert cov["by_type"]["endpoint"]["reached"] >= 1

    # Scope is unchanged by the asset wiring: an out-of-allowlist host is still refused
    # (before any execution), so no out-of-scope asset could ever be registered.
    with pytest.raises(ScopeError):
        GuardedRunner().run("curl http://evil.example.com", target="evil.example.com")
