"""``ares-blue-v2-sweep`` phases and exits (task 5.2): the merged first exit, the capped
``sweep_query``, the tolerant ``finish_sweep``, the graph as a source of triage targets and
complete refusal messages. Scripted FakeLLM and a fake sandbox; no model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from armkit import offered
from bluefakes import calls, say
from v2kit import (
    ANALYZE,
    FIX_FILE,
    HIT_LINES,
    QUERY,
    ROUTES,
    entry,
    make_deps,
    siblings_task,
    tool_results,
    triage,
    v2cfg,
)

from ares.blue.arms.v2_sweep import V2SweepArm
from ares.blue.config import V2Config
from ares.blue.loop import FakeLLM
from ares.eval.blue.protocol import BlueSystem


def _run(tmp: Path, script: list[Any], config: V2Config | None = None, **kw: Any):  # type: ignore[no-untyped-def]
    task, original = siblings_task(tmp)
    llm = FakeLLM(script)
    arm = V2SweepArm(make_deps(llm, tmp), config or v2cfg("ares-blue-v2-sweep"))
    return arm.remediate(task), llm, task


def _note(res, title: str) -> Any:  # type: ignore[no-untyped-def]
    note = next(n for n in res.harness_notes if n.startswith(f"[ARES {title}]"))
    return json.loads(note.split("\n", 1)[1])


STOP = [say(), say(), say()]  # ends a run: three replies without a tool call


def test_it_is_a_blue_system_and_rejects_another_arms_config(tmp_path: Path) -> None:
    arm = V2SweepArm(make_deps(FakeLLM([]), tmp_path))
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-v2-sweep"
    import pytest

    with pytest.raises(ValueError, match="configuration of"):
        V2SweepArm(make_deps(FakeLLM([]), tmp_path), V2Config.model_validate(
            {"arm": "ares-blue-v2"}))


def test_the_merged_first_exit_advances_to_sweep_in_one_call(tmp_path: Path) -> None:
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), *STOP])
    assert offered(llm.calls[0][1]) == {"read", "read_many", "search", "list", "graph_query",
                                        "finish_analysis"}
    assert tool_results(llm, 1)[0].startswith("analyze artefact recorded")
    assert offered(llm.calls[1][1]) == {"read", "read_many", "search", "sweep_query",
                                        "graph_query", "finish_sweep"}
    arts = _note(res, "phase artefacts")
    assert [a["phase"] for a in arts] == ["analyze"]
    assert arts[0]["artefact"]["invariant"].startswith("only the owner")
    assert arts[0]["artefact"]["sink_hypotheses"][0]["file"] == ROUTES
    assert res.usage.tool_calls == 1  # one call for the whole Analyze phase exit


def test_an_analysis_naming_a_missing_file_is_refused_with_every_missing_file(
        tmp_path: Path) -> None:
    bad = {"sink_hypotheses": [{"file": "nope.py", "symbol": "a", "evidence": "e"},
                               {"file": "../out.py", "symbol": "b", "evidence": "e"},
                               {"file": ROUTES, "symbol": "c", "evidence": "e"}],
           "invariant": "i", "pattern": "p"}
    res, llm, _ = _run(tmp_path, [calls(("finish_analysis", bad)), calls(ANALYZE), *STOP])
    msg = tool_results(llm, 1)[0]
    assert msg.startswith("error: refused: every sink hypothesis must name a workspace file")
    assert "nope.py (no such file)" in msg and "../out.py" in msg  # all of them, at once
    assert tool_results(llm, 2)[1].startswith("analyze artefact recorded")
    assert _note(res, "v2 diagnostics")["phase_exit_rejections"] == 1


def test_the_fifth_sweep_query_is_refused_with_the_count_and_charged(tmp_path: Path) -> None:
    queries = [("sweep_query", {"regex": rf"session\.query\(\w+\)\.get\(item_id\)|x{i}",
                                "glob": "*.py"}) for i in range(5)]
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), *[calls(q) for q in queries], *STOP])
    results = tool_results(llm)
    assert results[1].startswith("6 hit(s)") and results[4].startswith("6 hit(s)")
    assert results[5].startswith("error: refused: 4 of 4 sweep queries used")
    assert res.usage.tool_calls == 6  # the refusal was charged as a call
    d = _note(res, "v2 diagnostics")
    assert d["sweep_queries"] == 4 and d["phase_exit_rejections"] == 0


def test_the_query_cap_is_a_knob_and_a_bad_regex_does_not_use_a_slot(tmp_path: Path) -> None:
    cfg = V2Config.model_validate({"arm": "ares-blue-v2-sweep", "sweep_query_cap": 1})
    res, llm, _ = _run(tmp_path, [calls(ANALYZE),
                                  calls(("sweep_query", {"regex": "(", "glob": "*.py"})),
                                  calls(QUERY), calls(QUERY), *STOP], cfg)
    results = tool_results(llm)
    assert "bad regular expression" in results[1] and results[2].startswith("6 hit(s)")
    assert results[3].startswith("error: refused: 1 of 1 sweep queries used")


def test_partial_triage_is_accepted_and_the_omitted_hits_are_auto_unsure(
        tmp_path: Path) -> None:
    three = [entry(13, "safe"), entry(24, "safe"), entry(68, "same-bug")]
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(QUERY),
                                  calls(("finish_sweep", {"triage": three})), *STOP])
    msg = tool_results(llm, 3)[2]
    assert msg.startswith("sweep triage recorded (1 same-bug hit(s) to patch).")
    assert "3 omitted hit(s) were auto-triaged as unsure" in msg
    rows = _note(res, "sweep triage")
    auto = [r for r in rows if r.get("auto")]
    assert {(r["file"], r["line"]) for r in auto} == {(ROUTES, 35), (ROUTES, 46), (ROUTES, 57)}
    assert all(r["verdict"] == "unsure" for r in auto)
    assert not any(r.get("auto") for r in rows if r["line"] in (13, 24, 68))
    assert _note(res, "v2 diagnostics")["auto_triaged"] == 3


def test_an_empty_triage_is_accepted_after_a_query_and_refused_before_any(
        tmp_path: Path) -> None:
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(("finish_sweep", {"triage": []})),
                                  calls(QUERY), calls(("finish_sweep", {"triage": []})),
                                  *STOP])
    results = tool_results(llm)
    assert results[1].startswith("error: refused: run at least one sweep_query or graph_query")
    assert "6 omitted hit(s) were auto-triaged as unsure" in results[3]
    assert [r["verdict"] for r in _note(res, "sweep triage")] == ["unsure"] * 6
    assert _note(res, "v2 diagnostics")["phase_exit_rejections"] == 1


def test_an_invented_hit_and_a_duplicate_are_refused_naming_each(tmp_path: Path) -> None:
    bad = {"triage": [entry(999, "safe"), entry(13, "safe"), entry(13, "same-bug"),
                      {"file": "ghost.py", "line": 4, "verdict": "safe", "evidence": "e"}]}
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(QUERY),
                                  calls(("finish_sweep", bad)),
                                  calls(("finish_sweep", triage(13, 24))), *STOP])
    msg = tool_results(llm, 3)[2]
    assert msg.startswith("error: refused: 2 triage entr(y/ies) were never shown")
    assert "routes.py:999" in msg and "ghost.py:4" in msg
    assert "hit(s) triaged more than once: routes.py:13" in msg  # all problems, one message
    assert tool_results(llm, 4)[3].startswith("sweep triage recorded")
    assert _note(res, "v2 diagnostics")["phase_exit_rejections"] == 1


def test_a_malformed_entry_is_refused_naming_every_invalid_field(tmp_path: Path) -> None:
    bad = {"triage": [{"file": ROUTES, "line": 0, "verdict": "maybe", "evidence": ""},
                      {"file": ROUTES, "line": 13}]}
    _res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(QUERY),
                                   calls(("finish_sweep", bad)), *STOP])
    msg = tool_results(llm, 3)[2]
    assert msg.startswith("error: invalid arguments for finish_sweep")
    for needle in ("triage.0.line", "triage.0.verdict", "triage.0.evidence", "triage.1.verdict",
                   "triage.1.evidence"):
        assert needle in msg  # every invalid field, in one message


def test_a_route_shown_only_by_siblings_is_a_valid_triage_target(tmp_path: Path) -> None:
    sib = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
    only_graph = {"triage": [entry(10, "same-bug")]}  # PUT /notes: shown by siblings only
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(sib),
                                  calls(("finish_sweep", only_graph)), *STOP])
    msg = tool_results(llm, 3)[2]
    assert msg.startswith("sweep triage recorded (1 same-bug hit(s) to patch).")
    assert "auto-triaged" not in msg  # no sweep_query hit was left out: there were none
    assert _note(res, "sweep triage") == [
        {"file": ROUTES, "line": 10, "verdict": "same-bug", "evidence": "read it"}]
    assert _note(res, "v2 diagnostics")["graph"]["queries"]["siblings"] == 1


def test_a_line_no_result_showed_is_not_a_target_even_when_a_graph_query_ran(
        tmp_path: Path) -> None:
    outline = ("graph_query", {"kind": "outline", "path": ROUTES, "max_rows": 3})
    _res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(outline),
                                   calls(("finish_sweep", {"triage": [entry(65, "safe")]})),
                                   *STOP])
    assert "routes.py:65" in tool_results(llm, 3)[2] and "never shown" in tool_results(llm, 3)[2]


def test_the_gate_message_is_complete_two_hits_and_a_malformed_resolution(
        tmp_path: Path) -> None:
    sweep = {"triage": [entry(13, "same-bug"), entry(24, "same-bug")]}
    far_edit = ("edit", {"path": ROUTES, "old": "    item = session.query(File).get(item_id)\n"
                                                "    item.title",
                         "new": "    item = session.query(File).get(item_id)\n"
                                "    if item.owner_id != current_user.id:\n"
                                "        abort(403)\n    item.title"})
    bad = ("finish_patch", {"resolved_elsewhere": [
        {"hit": f"{ROUTES}:13", "by": "nowhere", "justification": "shared helper"}]})
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(QUERY), calls(("finish_sweep", sweep)),
                                  calls(far_edit), calls(bad), *STOP])
    msg = tool_results(llm, 5)[4]
    assert msg.startswith("error: refused: Patch cannot end yet:")
    assert "routes.py:13" in msg and "routes.py:24" in msg  # both unpatched hits
    assert "resolved_elsewhere.by 'nowhere' is not a file:line" in msg  # the malformed field
    assert msg.count("refused:") == 1  # ONE message
    assert _note(res, "v2 diagnostics")["phase_exit_rejections"] == 1


def test_the_sweep_query_wins_back_nothing_the_frozen_arm_did_not_offer(
        tmp_path: Path) -> None:
    """The v2 sweep keeps the frozen sweep_query semantics: same machinery, same hits."""
    res, llm, _ = _run(tmp_path, [calls(ANALYZE), calls(QUERY), *STOP])
    text = tool_results(llm, 2)[1]
    assert text.splitlines()[0].startswith("6 hit(s) (view=raw)")
    assert [ln.split(":")[1] for ln in text.splitlines()[1:]] == [str(n) for n in HIT_LINES]
    _ = (FIX_FILE, res)
