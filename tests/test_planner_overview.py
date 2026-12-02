"""Planner overview, lookups, summaries and revival (MT-4, MT-5, MT-6, MT-9, MT-10, MT-11)."""

from __future__ import annotations

import re

from ares.red.graph import Store
from ares.red.graph.types import NodeKind
from ares.red.planner.grouping import Block
from ares.red.planner.overview import expand_summary, node_detail, render
from ares.red.planner.store_v2 import IntentRefused, V2Graph
from ares.red.planner.summaries import maintain


def _setup(store: Store) -> tuple[V2Graph, int]:
    g = V2Graph(store, "r1")
    store.add_node("r1", NodeKind.GOAL, state="open", label="find idor")
    origin = store.add_node("r1", NodeKind.FACT, state="origin", label="authorized target")
    return g, origin


def _done_intent(g: V2Graph, parents: list[int], text: str) -> tuple[int, int]:
    i = g.add_intent(f"intent {text}", parents)
    assert g.claim(i)
    f = g.record_fact(i, summary=f"fact {text}", evidence=f"evidence {text}",
                      confidence="observed")  # fmt: skip
    g.settle(i, "done")
    return i, f


def _section(text: str, title: str) -> list[str]:
    lines = text.splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith(title))
    out = []
    for line in lines[start + 1 :]:
        if not line.startswith("- "):
            break
        out.append(line)
    return out


def test_caps_open_intents_and_facts() -> None:  # MT-11
    with Store(":memory:") as store:
        g, origin = _setup(store)
        for n in range(30):
            _done_intent(g, [origin], f"f{n}")
        for n in range(40):
            g.add_intent(f"open {n}", [origin], priority=n % 10)
        text = render(g)
        assert len(_section(text, "OPEN INTENTS")) == 30
        assert len(_section(text, "RECENT FACTS")) == 20
        assert len(_section(text, "RECENTLY SETTLED")) == 12
        opens = _section(text, "OPEN INTENTS")
        assert "p=9" in opens[0]  # by priority


def test_older_supporting_fact_shown_by_id_and_retrievable() -> None:  # MT-4
    with Store(":memory:") as store:
        g, origin = _setup(store)
        _, old_fact = _done_intent(g, [origin], "OLD-SUPPORT")
        for n in range(25):
            _done_intent(g, [origin], f"newer{n}")
        live = g.add_intent("follow up the old fact", [old_fact])
        text = render(g)
        assert "evidence OLD-SUPPORT" not in text and "fact OLD-SUPPORT" not in text  # no inlining
        live_line = next(line for line in text.splitlines() if line.startswith(f"- #{live} "))
        assert f"parents #{old_fact}" in live_line
        assert "evidence OLD-SUPPORT" in node_detail(g, old_fact)


def test_no_secrets_in_overview() -> None:
    with Store(":memory:") as store:
        g, origin = _setup(store)
        _done_intent(g, [origin], "Authorization: Bearer tok_secret_alice")
        assert "tok_secret_alice" not in render(g)


def _cold_branches(g: V2Graph, origin: int, n: int) -> list[tuple[int, int]]:
    return [_done_intent(g, [origin], f"b{k}") for k in range(n)]


def _run_rounds(g: V2Graph, rounds: int, summarize) -> list:
    return [maintain(g, g.next_round(), summarize) for _ in range(rounds)]


def test_minor_fold_at_threshold_keeps_members_intact() -> None:  # MT-9
    with Store(":memory:") as store:
        g, origin = _setup(store)
        pairs = _cold_branches(g, origin, 10)  # 20 cold nodes (10 intents + 10 facts)
        before = {k: (v["evidence"], v["state"], v["label"]) for k, v in g.rows().items()}
        calls: list[str] = []

        def summarize(system: str, data: str) -> str:
            calls.append(data)
            assert "<untrusted-data>" in data
            return "folded branch: " + ",".join(re.findall(r"member #(\d+)", data))

        reports = _run_rounds(g, 7, summarize)
        assert sum(len(r.created) for r in reports[:6]) == 0  # not before R=6 rounds
        assert reports[6].created  # eligible at round 7 (stamped round 1)
        covered = g.covered_ids()
        assert {i for p in pairs for i in p} <= covered
        after = g.rows()
        for k, v in before.items():
            assert (after[k]["evidence"], after[k]["state"], after[k]["label"]) == v
        text = render(g)
        assert "SUMMARIES" in text and "folded branch" in text
        assert len(_section(text, "RECENT FACTS")) == 0  # all hidden: covered and cold
        sid = int(g.active_summaries()[0]["id"])
        assert "evidence b" in expand_summary(g, sid)  # folded evidence retrievable


def test_below_threshold_nothing_folds() -> None:
    with Store(":memory:") as store:
        g, origin = _setup(store)
        _cold_branches(g, origin, 5)  # 10 cold nodes < 20
        reports = _run_rounds(g, 8, lambda s, d: "x")
        assert not any(r.created for r in reports)


def test_summarizer_failure_is_harmless() -> None:  # MT-10
    with Store(":memory:") as store:
        g, origin = _setup(store)
        _cold_branches(g, origin, 10)
        before = g.rows()

        def boom(system: str, data: str) -> str:
            raise RuntimeError("provider down")

        reports = _run_rounds(g, 7, boom)
        assert reports[6].failures > 0 and not reports[6].created
        assert g.active_summaries() == []
        assert {k: v["state"] for k, v in g.rows().items()} == {
            k: v["state"] for k, v in before.items()
        }


def test_revival_shows_member_again_and_keeps_summary() -> None:  # MT-5
    with Store(":memory:") as store:
        g, origin = _setup(store)
        pairs = _cold_branches(g, origin, 10)
        _run_rounds(g, 7, lambda s, d: "summary text")
        _, fact = pairs[0]
        assert f"- #{fact} " not in "\n".join(_section(render(g), "RECENT FACTS"))
        g.add_intent("revisit", [fact])  # a live intent names the covered fact
        text = render(g)
        assert any(line.startswith(f"- #{fact} ") for line in _section(text, "RECENT FACTS"))
        assert g.active_summaries()  # summary still listed


def test_summary_cannot_ground_an_intent() -> None:  # MT-6
    with Store(":memory:") as store:
        g, origin = _setup(store)
        i, f = _done_intent(g, [origin], "x")
        sid = g.create_summary(Block((i, f), ()), "s", "sig")
        try:
            g.add_intent("from a summary", [sid])
        except IntentRefused:
            pass
        else:  # pragma: no cover
            raise AssertionError("a summary must never ground an intent")


def test_major_reconcile_reuses_unchanged_without_model_call() -> None:
    with Store(":memory:") as store:
        g, origin = _setup(store)
        _cold_branches(g, origin, 10)
        _run_rounds(g, 7, lambda s, d: "first")
        active = g.active_summaries()
        calls: list[int] = []

        def counting(system: str, data: str) -> str:
            calls.append(1)
            return "second"

        report = maintain(g, g.next_round(), counting, major_m=1)
        assert sorted(report.reused) == sorted(int(s["id"]) for s in active)
        assert calls == [] and report.superseded == []
