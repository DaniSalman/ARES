"""v2 worker, planner and engine (openspec ``add-v2-planner-engine`` 3.x/4.x).

Model decisions are scripted. Unit tests use fake target actions; the end-to-end tests drive
the live Lab 001 through the real scope guard and the real confirmer, so ``confirmed`` there is
a genuine executed proof.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable

import httpx
import pytest

import ares.cli as cli
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.confirm import replay
from ares.red.engine import Objective, Step, Target
from ares.red.graph import Store
from ares.red.graph.types import NodeKind
from ares.red.model import ModelReply, ToolCall
from ares.red.planner.actions import ActionResult, TargetActions, V1Actions
from ares.red.planner.planner import run_planner_round
from ares.red.planner.store_v2 import V2Graph
from ares.red.planner.worker import run_worker
from ares.red.planner_engine import PlannerRedEngine
from ares.tooling.runner import GuardedRunner

TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")
OBJ = Objective(vuln_classes=(VulnClass.IDOR,), max_steps=30)

Reply = ModelReply | Callable[[list[dict]], ModelReply]


class Scripted:
    """Replies in order; a callable reply sees the messages (to read ids from the overview)."""

    def __init__(self, replies: list[Reply]) -> None:
        self.replies = list(replies)
        self.calls = 0

    def complete(self, messages, tools):
        self.calls += 1
        if not self.replies:
            return ModelReply(text="done", tool_call=None)
        r = self.replies.pop(0)
        return r(messages) if callable(r) else r


def call(name: str, **args) -> ModelReply:
    return ModelReply(text=f"calling {name}", tool_call=ToolCall(name, args))


def say(text: str) -> ModelReply:
    return ModelReply(text=text, tool_call=None)


class FakeActions(TargetActions):
    def __init__(self, bodies: dict[str, str] | None = None) -> None:
        self.bodies = bodies or {}
        self.sent: list[str] = []

    def http(self, method: str, url: str, identity: str = "") -> ActionResult:
        if "evil.example" in url:
            return ActionResult("refused", "REFUSED (out of scope): evil.example")
        self.sent.append(url)
        return ActionResult("ok", f"[200 OK] {method} {url}\n{self.bodies.get(url, '{}')}")

    def command(self, command: str, target: str) -> ActionResult:
        return ActionResult("ok", "[exit 0] ok")

    def emit_finding(self, collector: list[Finding], **kw: str) -> Finding:
        f = Finding(id="F-1", title=kw["title"], vuln_class=VulnClass.IDOR,
                    target=TARGET.base_url, verdict=Verdict.REJECTED,
                    poc=ProofOfConcept(reproduction_vector="x", observed_side_effect="y",
                                       tool="t"))  # fmt: skip
        collector.append(f)
        return f


def _graph(store: Store) -> tuple[V2Graph, int]:
    g = V2Graph(store, "r1")
    store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
    origin = store.add_node("r1", NodeKind.FACT, state="origin", label="authorized target")
    return g, origin


def _work(g: V2Graph, intent: int, client, actions=None, max_turns: int = 10):
    assert g.claim(intent)
    recorder: list[Step] = []
    res = run_worker(client=client, graph=g, intent_id=intent, target=TARGET, objective=OBJ,
                     actions=actions or FakeActions(), collector=[], recorder=recorder,
                     max_turns=max_turns)  # fmt: skip
    return res, recorder


# --- worker -----------------------------------------------------------------------


def test_worker_runs_many_actions_under_one_intent_and_records_fact() -> None:
    url = "http://127.0.0.1:4001/api/documents/"
    actions = FakeActions({url + "2": '{"owner": "bob"}'})
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("enumerate documents", [origin])
        client = Scripted([
            call("get_intent_context"),
            call("http_request", method="GET", url=url + "1", identity="alice"),
            call("http_request", method="GET", url=url + "2", identity="alice"),
            call("http_request", method="GET", url=url + "3", identity="alice"),
            call("record_fact", summary="doc 2 owned by bob", evidence='{"owner": "bob"}',
                 confidence="observed"),
            say("doc 2 belongs to bob and is readable by alice"),
        ])  # fmt: skip
        res, steps = _work(g, i, client, actions)
        assert res.state == "done" and len(res.facts) == 1
        assert [a.seq for a in g.actions(i)] == [1, 2, 3]
        assert g.parents(res.facts[0], "produces") == [i]
        assert g.node(i)["state"] == "done"
        assert all(s.action.startswith(f"[intent #{i}]") for s in steps)
        assert g.rows()[res.facts[0]]["confidence"] == "observed"
        assert not [r for r in g.rows().values() if r["kind"] == "intent" and r["id"] != i]


def test_unquoted_observed_fact_is_refused() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        client = Scripted([
            call("record_fact", summary="admin panel exists", evidence="GET /admin 200",
                 confidence="observed"),
            call("record_fact", summary="admin panel may exist", evidence="GET /admin 200",
                 confidence="inferred"),
            say("done"),
        ])  # fmt: skip
        res, steps = _work(g, i, client)
        assert "REFUSED" in steps[0].observation
        assert len(res.facts) == 1 and g.rows()[res.facts[0]]["confidence"] == "inferred"


def test_out_of_scope_request_refused_and_recorded() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        actions = FakeActions()
        client = Scripted([call("http_request", method="GET", url="http://evil.example/x"),
                           say("done")])  # fmt: skip
        _, steps = _work(g, i, client, actions)
        assert actions.sent == []
        assert g.actions(i)[0].status == "refused" and "REFUSED" in steps[0].observation


def test_real_scope_guard_refuses_before_any_connection() -> None:
    real = V1Actions(TARGET, [], GuardedRunner())
    res = real.http("GET", "http://example.com/")
    assert res.status == "refused" and res.exchange is None
    assert real.command("curl http://example.com", "example.com").status == "refused"


def test_model_error_blocks_without_writing_a_fact() -> None:
    class Boom:
        def complete(self, messages, tools):
            raise RuntimeError("provider 500")

    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        res, _ = _work(g, i, Boom())
        assert res.state == "blocked"
        assert g.children(i, "produces") == []


def test_turn_budget_exhausts_intent() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        loop = [call("get_intent_context") for _ in range(10)]
        res, _ = _work(g, i, Scripted(loop), max_turns=3)
        assert res.state == "exhausted" and g.node(i)["state"] == "exhausted"


def test_thinking_only_answer_is_nudged_at_most_twice() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        client = Scripted([say(""), say(""), say(""), say("never reached")])
        res, _ = _work(g, i, client)
        assert res.state == "done" and client.calls == 3  # first + 2 nudges


def test_worker_never_has_an_intent_creating_tool() -> None:
    seen: list[list[str]] = []

    class Spy(Scripted):
        def complete(self, messages, tools):
            seen.append([t["function"]["name"] for t in tools])
            return super().complete(messages, tools)

    with Store(":memory:") as store:
        g, origin = _graph(store)
        _work(g, g.add_intent("probe", [origin]), Spy([say("done")]))
    assert "add_intent" not in seen[0] and "http_request" in seen[0]


# --- planner ------------------------------------------------------------------------


def _round(g: V2Graph, client) -> object:
    g.next_round()
    return run_planner_round(client=client, graph=g, target=TARGET, objective=OBJ,
                             recorder=[], max_turns=8)  # fmt: skip


def test_planner_adds_grounded_intent_and_has_no_target_tools() -> None:
    names: list[str] = []

    class Spy(Scripted):
        def complete(self, messages, tools):
            names.extend(t["function"]["name"] for t in tools)
            return super().complete(messages, tools)

    with Store(":memory:") as store:
        g, origin = _graph(store)
        res = _round(g, Spy([call("add_intent", summary="probe docs", parent_ids=[origin],
                                  priority=7), say("planned")]))  # fmt: skip
        assert len(res.created) == 1 and g.parents(res.created[0], "derived_from") == [origin]
        assert "http_request" not in names and "run_command" not in names


def test_planner_refused_ungrounded_intent() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        goal = next(r["id"] for r in g.rows().values() if r["kind"] == "goal")
        res = _round(g, Scripted([call("add_intent", summary="x", parent_ids=[goal]),
                                  say("ok")]))  # fmt: skip
        assert res.created == [] and res.refused == 1


def test_goal_met_requires_confirmed_finding() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        res = _round(g, Scripted([call("goal_met", finding_ids=[origin], rationale="x"),
                                  say("ok")]))  # fmt: skip
        assert res.goal_met is False


# --- engine ---------------------------------------------------------------------------


def test_engine_stalls_after_two_empty_rounds() -> None:
    planner = Scripted([say("nothing"), say("nothing"), say("never")])
    engine = PlannerRedEngine(planner, actions=FakeActions(), summarizer=lambda s, d: "x")
    trace = engine.run(TARGET, OBJ)
    assert engine.stop_reason == "stalled" and trace.findings == []


def test_engine_finish_stops() -> None:
    engine = PlannerRedEngine(Scripted([call("finish", reason="nothing left")]),
                              actions=FakeActions(), summarizer=lambda s, d: "x")  # fmt: skip
    engine.run(TARGET, OBJ)
    assert engine.stop_reason == "finished"


def test_engine_budget_stops() -> None:
    def add_intent(messages):
        origin = re.search(r"- #(\d+) \S+ origin", messages[-1]["content"]).group(1)
        return call("add_intent", summary="probe", parent_ids=[int(origin)])

    planner = Scripted([add_intent, say("ok")] * 10)
    worker = Scripted([call("get_intent_context")] * 50)
    engine = PlannerRedEngine(planner, worker_client=worker, actions=FakeActions(),
                              summarizer=lambda s, d: "x", worker_max_turns=3)  # fmt: skip
    engine.run(TARGET, Objective(vuln_classes=(VulnClass.IDOR,), max_steps=5))
    assert engine.stop_reason == "budget"


# --- end to end against the live lab (real scope guard + real confirmer) ----------------

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
DOC = "http://127.0.0.1:4001/api/documents/2"


def _origin_id(messages) -> int:
    text = next(m["content"] for m in messages if "GRAPH OVERVIEW" in str(m.get("content")))
    return int(re.search(r"- #(\d+) \S+ origin", text).group(1))


def _confirmed_id(messages) -> int:
    text = next(m["content"] for m in messages if "GRAPH OVERVIEW" in str(m.get("content")))
    return int(re.search(r"- #(\d+) verdict=confirmed", text).group(1))


def _e2e_clients():
    planner = Scripted([
        lambda m: call("add_intent", summary="Check if alice can read bob's document 2",
                       parent_ids=[_origin_id(m)], priority=8),
        say("planned one intent"),
        lambda m: call("goal_met", finding_ids=[_confirmed_id(m)],
                       rationale="confirmed IDOR"),
        say("objective met"),
    ])  # fmt: skip
    worker = Scripted([
        call("get_intent_context"),
        call("http_request", method="GET", url=DOC, identity="alice"),
        call("record_fact", summary="alice can read bob's document 2",
             evidence="CONFIDENTIAL: Globex", confidence="observed"),
        call("emit_finding", title="IDOR on /api/documents/:id", vuln_class="idor",
             reproduction_vector="GET /api/documents/2 as alice",
             observed_side_effect="Bob's confidential document returned to Alice",
             object_path="/api/documents/2", attacker="alice", victim="bob",
             compare_pointer="/document"),
        say("IDOR proven and confirmed"),
    ])  # fmt: skip
    return planner, worker


@needs_node
def test_e2e_planner_engine_confirms_idor_on_live_lab(tmp_path) -> None:
    from ares.red.targets import start_lab001

    lab = start_lab001()
    try:
        planner, worker = _e2e_clients()
        engine = PlannerRedEngine(
            planner, worker_client=worker, identities=lab.identities,
            trace_path=tmp_path / "trace.jsonl", graph_path=tmp_path / "graph.db",
            summarizer=lambda s, d: "summary",
        )  # fmt: skip
        trace = engine.run(lab.target, OBJ)
        assert engine.stop_reason == "goal_met"
        assert len(trace.findings) == 1
        finding = trace.findings[0]
        assert finding.verdict is Verdict.CONFIRMED
        assert finding.poc is not None and replay(finding.poc, lab.target) is True
        leaked = httpx.get(DOC.replace("127.0.0.1:4001", lab.target.base_url.split("//")[1]),
                           headers={"Authorization": "Bearer tok_alice"}, timeout=2.0)
        assert "CONFIDENTIAL: Globex" in leaked.text

        with Store(tmp_path / "graph.db") as store:
            task = store._conn.execute("SELECT task_id FROM run_rounds").fetchone()[0]
            g = V2Graph(store, task)
            rows = g.rows()
            intents = [r for r in rows.values() if r["kind"] == "intent"]
            assert len(intents) == 1 and intents[0]["state"] == "done"
            iid = int(intents[0]["id"])
            origin = next(k for k, r in rows.items() if r["state"] == "origin")
            assert g.parents(iid, "derived_from") == [origin]
            fnode = next(k for k, r in rows.items() if r["kind"] == "finding")
            assert g.parents(fnode, "yields") == [iid]
            assert rows[fnode]["verdict"] == "confirmed"
            assert any(r["state"] == "met" for r in rows.values() if r["kind"] == "goal")
            assert [a.tool for a in g.actions(iid)] == ["http_request", "emit_finding"]
        lines = (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        assert lines and all("tok_alice" not in line for line in lines)
    finally:
        lab.stop()


@needs_node
def test_e2e_cli_engine_planner(tmp_path, monkeypatch) -> None:
    planner, worker = _e2e_clients()
    # The CLI builds ONE client for planner and worker: script the calls in run order
    # (round-1 planner, the worker's intent, round-2 planner).
    combined = Scripted(planner.replies[:2] + worker.replies + planner.replies[2:])
    monkeypatch.setattr(cli, "_build_client", lambda: combined)
    out, trace = tmp_path / "findings.json", tmp_path / "trace.jsonl"
    rc = cli.main(["run-red", "--engine", "planner", "--target", "lab001",
                   "--trace", str(trace), "--out", str(out),
                   "--graph", str(tmp_path / "g.db")])  # fmt: skip
    assert rc == 0
    findings = json.loads(out.read_text(encoding="utf-8"))
    assert len(findings) == 1 and findings[0]["verdict"] == "confirmed"
    assert trace.read_text(encoding="utf-8").strip()
