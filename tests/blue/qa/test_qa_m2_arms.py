"""QA round M2 (cad3453..30d2449): adversarial FakeLLM scenarios for the four Blue arms.

Scripted FakeLLM conversations only: no model call, no container, no network
(``git apply`` in the sample ranker runs locally on scratch copies). Tests marked
``xfail(strict=True, reason="QA3-<n>")`` demonstrate a reported bug.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arms"))

from armkit import FIX, SUBMIT, make_task, offered  # noqa: E402
from bluefakes import FakeSandbox, calls, say  # noqa: E402

from ares.blue import BlueAgent  # noqa: E402
from ares.blue.arms import ArmDeps  # noqa: E402
from ares.blue.arms.phased import PhasedArm  # noqa: E402
from ares.blue.arms.sample import SampleArm  # noqa: E402
from ares.blue.arms.single import SingleArm  # noqa: E402
from ares.blue.arms.sweep import SweepArm  # noqa: E402
from ares.blue.config import BlueConfig, RankerReserve  # noqa: E402
from ares.blue.loop import MAX_RESULT_BYTES, FakeLLM, LLMReply, ToolCall, tool_call  # noqa: E402
from ares.eval.blue.protocol import BASE_TOOLS, Budget, Usage  # noqa: E402
from ares.eval.blue.render import (  # noqa: E402
    blind_allowed_text,
    exact_payload_tokens,
    payload_source,
)
from ares.eval.blue.run import infra_failure  # noqa: E402
from ares.eval.blue.sandbox import SandboxSpec  # noqa: E402
from ares.eval.blue.workspace import tree_diff  # noqa: E402
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass  # noqa: E402
from ares.red.engine import AttackTrace, Objective, Step, Target  # noqa: E402

SINK = {"file": "app.py", "symbol": "get", "evidence": "no owner check"}
LOCALIZE = ("finish_localize", {"sink_hypotheses": [SINK]})
ROOT = ("finish_root_cause", {"invariant": "only the owner reads a doc",
                              "pattern": "return doc without an owner check"})
VERIFY = ("finish_verify", {"verify_log": "tests pass"})
BACK = ("back_to_patch", {"reason": "still leaks"})
READ = ("read", {"path": "app.py"})
QUERY = ("sweep_query", {"regex": r"return doc\b", "glob": "*.py"})
# armkit.APP: `return doc` on lines 2 (get, the sink FIX patches) and 6 (put)
TRIAGE = ("finish_sweep", {"triage": [
    {"file": "app.py", "line": 2, "verdict": "same-bug", "evidence": "no owner check"},
    {"file": "app.py", "line": 6, "verdict": "safe", "evidence": "put checks elsewhere"}]})


def _deps(llm: FakeLLM, tmp: Path, **kw: Any) -> ArmDeps:
    return ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces", **kw)


def _tool_msgs(llm: FakeLLM) -> list[dict[str, Any]]:
    return [m for m in llm.calls[-1][0] if m["role"] == "tool"]


def _note(res: Any, label: str) -> str:
    """A harness note (M3-0 / V1: in harness_notes, never in final_report)."""
    assert "[ARES" not in res.final_report
    return next(n for n in res.harness_notes if n.startswith(label))


def _result_of(llm: FakeLLM, name: str) -> list[str]:
    return [m["content"] for m in _tool_msgs(llm) if m["name"] == name]


# --------------------------------------------------------------------------- #
# Phased / sweep: out-of-order exits, later-phase tools, submit in Localize
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("arm_cls", [PhasedArm, SweepArm])
def test_exit_tools_out_of_order_and_later_phase_tools_are_refused(
    tmp_path: Path, arm_cls: type[PhasedArm],
) -> None:
    task, original = make_task(tmp_path)
    script = [
        calls(SUBMIT),                       # Localize: submit (Report's exit)
        calls(ROOT),                         # Localize: next phase's exit
        calls(VERIFY), calls(BACK),          # Localize: Verify's exits
        calls(FIX),                          # Localize: edit (Patch tool)
        calls(("shell", {"cmd": "id"})),     # Localize: shell (Verify tool)
        calls(QUERY),                        # Localize: sweep_query (Sweep tool)
        calls(LOCALIZE),                     # valid
        calls(LOCALIZE),                     # Root-cause: the previous phase's exit again
        calls(FIX),                          # Root-cause: edit
        calls("finish_patch"),               # Root-cause: a later exit
        say(), say(), say(),
    ]
    llm = FakeLLM(script)
    res = arm_cls(_deps(llm, tmp_path)).remediate(task)
    tool_text = [m["content"] for m in _tool_msgs(llm)]
    assert len(tool_text) == 11
    assert all("not available" in t for i, t in enumerate(tool_text) if i != 7), tool_text
    assert tool_text[7].startswith("localize artefact recorded")
    assert (task.workspace / "app.py").read_text() == (original / "app.py").read_text()
    assert res.diff == "" and res.finding_verdict is None and res.stopped_by == "no_tool"


def test_trailing_json_in_localize_is_not_a_submission(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    final = json.dumps(SUBMIT[1])
    llm = FakeLLM([say(f"Done.\n```json\n{final}\n```"), say(final), say(final)])
    res = PhasedArm(_deps(llm, tmp_path)).remediate(task)
    assert res.stopped_by == "no_tool" and res.finding_verdict is None


def test_parallel_calls_after_a_phase_exit_are_not_executed(tmp_path: Path) -> None:
    """[finish_localize, edit] in one reply: the phase ends, the edit never runs."""
    task, original = make_task(tmp_path)
    llm = FakeLLM([calls(LOCALIZE, FIX), say(), say(), say()])
    res = PhasedArm(_deps(llm, tmp_path)).remediate(task)
    edit = _result_of(llm, "edit")
    assert edit and "not executed" in edit[0]
    assert (task.workspace / "app.py").read_text() == (original / "app.py").read_text()
    assert res.diff == ""


def test_three_loopbacks_the_third_is_refused_and_verify_must_finish(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
              calls(BACK), calls("finish_patch"), calls(BACK), calls("finish_patch"),
              calls(BACK), calls(BACK),            # 3rd and 4th: refused, still in Verify
              calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = PhasedArm(_deps(llm, tmp_path)).remediate(task)
    backs = _result_of(llm, "back_to_patch")
    assert [("loop-back limit" in b) for b in backs] == [False, False, True, True]
    assert res.finding_verdict == "fixed"
    report = json.loads(_note(res, "[ARES phase artefacts]").split("\n", 1)[1])
    assert [a["exit"] for a in report].count("back_to_patch") == 2
    # Verify offers no edit tool, even after the limit is reached
    assert not offered(llm.calls[9][1]) & {"edit", "write"}


@pytest.mark.parametrize("bad", [
    ("finish_root_cause", {"invariant": "x"}),                                   # missing
    ("finish_root_cause", {"invariant": "x", "pattern": "y", "extra": 1}),       # extra key
    ("finish_root_cause", {"invariant": "", "pattern": "y"}),                    # empty
    ("finish_root_cause", {"invariant": ["x"], "pattern": "y"}),                 # wrong type
])
def test_malformed_exit_args_are_refused_and_the_phase_goes_on(
    tmp_path: Path, bad: tuple[str, dict[str, Any]],
) -> None:
    task, _ = make_task(tmp_path)
    parse_error = LLMReply(tool_calls=[ToolCall(id="", name="finish_root_cause", args={},
                                                error="Expecting value")])
    llm = FakeLLM([calls(LOCALIZE), calls(bad), parse_error, calls(ROOT), say(), say(), say()])
    PhasedArm(_deps(llm, tmp_path)).remediate(task)
    results = _result_of(llm, "finish_root_cause")
    assert results[0].startswith("error: invalid arguments")
    assert "could not be parsed" in results[1]
    assert results[2].startswith("root_cause artefact recorded")
    assert offered(llm.calls[-1][1]) == {"read", "search", "edit", "write", "finish_patch"}


def test_sink_hypothesis_on_a_directory_or_an_escape_is_refused(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    llm = FakeLLM([
        calls(("finish_localize", {"sink_hypotheses": [{**SINK, "file": "tests"}]})),
        calls(("finish_localize", {"sink_hypotheses": [{**SINK, "file": "../original/app.py"}]})),
        calls(("finish_localize", {"sink_hypotheses": [SINK, {**SINK, "file": "nope.py"}]})),
        say(), say(), say()])
    PhasedArm(_deps(llm, tmp_path)).remediate(task)
    results = _result_of(llm, "finish_localize")
    assert len(results) == 3 and all(r.startswith("error:") for r in results)
    assert offered(llm.calls[-1][1]) == {"read", "search", "list", "finish_localize"}


@pytest.mark.parametrize("arm_cls", [PhasedArm, SweepArm])
def test_never_submitting_in_report_keeps_the_diff(tmp_path: Path,
                                                   arm_cls: type[PhasedArm]) -> None:
    task, original = make_task(tmp_path)
    prefix = [calls(LOCALIZE), calls(ROOT)]
    if arm_cls is SweepArm:
        prefix += [calls(QUERY), calls(TRIAGE)]
    llm = FakeLLM([*prefix, calls(FIX), calls("finish_patch"), calls(VERIFY),
                   say(), say(), say()])
    res = arm_cls(_deps(llm, tmp_path)).remediate(task)
    assert offered(llm.calls[-1][1]) == {"submit"}
    assert res.stopped_by == "no_tool" and res.finding_verdict is None
    assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff


# --------------------------------------------------------------------------- #
# Budget exhaustion in EVERY phase returns the current diff
# --------------------------------------------------------------------------- #

PHASED_PREFIX: dict[str, list[Any]] = {
    "localize": [],
    "root_cause": [LOCALIZE],
    "patch": [LOCALIZE, ROOT],
    "verify": [LOCALIZE, ROOT, FIX, "finish_patch"],
    "report": [LOCALIZE, ROOT, FIX, "finish_patch", VERIFY],
}
SWEEP_PREFIX: dict[str, list[Any]] = {
    "localize": [],
    "root_cause": [LOCALIZE],
    "sweep": [LOCALIZE, ROOT],
    "patch": [LOCALIZE, ROOT, QUERY, TRIAGE],
    "verify": [LOCALIZE, ROOT, QUERY, TRIAGE, FIX, "finish_patch"],
    "report": [LOCALIZE, ROOT, QUERY, TRIAGE, FIX, "finish_patch", VERIFY],
}
PHASE_EXITS = {"localize": "finish_localize", "root_cause": "finish_root_cause",
               "sweep": "finish_sweep", "patch": "finish_patch", "verify": "finish_verify",
               "report": "submit"}


@pytest.mark.parametrize(("arm_cls", "phase"), [
    *[(PhasedArm, p) for p in PHASED_PREFIX], *[(SweepArm, p) for p in SWEEP_PREFIX]])
@pytest.mark.parametrize("dimension", ["tool_calls", "tokens"])
def test_budget_exhaustion_in_every_phase_returns_the_current_diff(
    tmp_path: Path, arm_cls: type[PhasedArm], phase: str, dimension: str,
) -> None:
    prefix = (SWEEP_PREFIX if arm_cls is SweepArm else PHASED_PREFIX)[phase]
    if dimension == "tool_calls":
        budget = Budget(max_tokens=10_000_000, max_tool_calls=len(prefix) + 2, max_wall_s=3600)
        tail = [calls(READ)] * 10
    else:  # the in-phase reply reports a huge prompt: the next call cannot fit
        budget = Budget(max_tokens=1_000_000, max_tool_calls=200, max_wall_s=3600)
        tail = [LLMReply(tool_calls=[tool_call(*READ)], tokens_in=999_000, tokens_out=10)]
    task, original = make_task(tmp_path, budget=budget)
    llm = FakeLLM([calls(x) for x in prefix] + tail)
    res = arm_cls(_deps(llm, tmp_path)).remediate(task)
    assert res.stopped_by == "budget" and res.budget_exhausted is True
    assert res.diff == tree_diff(original, task.workspace)
    assert ("doc.owner" in res.diff) == (phase in {"verify", "report"})
    assert PHASE_EXITS[phase] in offered(llm.calls[-1][1])  # it stopped in that phase
    assert res.finding_verdict is None and "without submit (budget" in "\n".join(res.harness_notes)
    assert "[ARES" not in res.final_report


# --------------------------------------------------------------------------- #
# Sweep: triage contract
# --------------------------------------------------------------------------- #

NUMBERED = "".join(f"x{i} = {i}\n" if i != 20 else "SINK = request.args\n"
                   for i in range(1, 41))
NUM_FILES = {"app.py": NUMBERED, "other.py": "y = 1\n", "tests/test_app.py": "def test_a():\n"
             "    assert 1\n"}
NUM_LOCALIZE = ("finish_localize", {"sink_hypotheses": [
    {"file": "app.py", "symbol": "SINK", "evidence": "tainted"}]})
NUM_QUERY = ("sweep_query", {"regex": "SINK = ", "glob": "*.py"})


def _triage(*entries: tuple[str, int, str]) -> tuple[str, dict[str, Any]]:
    return ("finish_sweep", {"triage": [{"file": f, "line": n, "verdict": v, "evidence": "e"}
                                        for f, n, v in entries]})


def _sweep_to_patch(tmp: Path, triage: Any, edits: list[Any]) -> tuple[FakeLLM, Any]:
    task, _ = make_task(tmp, files=NUM_FILES)
    llm = FakeLLM([calls(NUM_LOCALIZE), calls(ROOT), calls(NUM_QUERY), calls(triage),
                   *[calls(e) for e in edits], calls("finish_patch"), say(), say(), say()])
    return llm, SweepArm(_deps(llm, tmp)).remediate(task)


def _line_edit(n: int, path: str = "app.py") -> tuple[str, dict[str, Any]]:
    if path != "app.py":
        return ("edit", {"path": path, "old": "y = 1\n", "new": "y = 2\n"})
    return ("edit", {"path": "app.py", "old": f"x{n} = {n}\n", "new": f"x{n} = 0\n"})


@pytest.mark.parametrize(("line", "accepted"), [(15, True), (25, True), (14, False),
                                                (26, False)])
def test_same_bug_patch_window_is_plus_minus_five_lines(tmp_path: Path, line: int,
                                                        accepted: bool) -> None:
    llm, _res = _sweep_to_patch(tmp_path, _triage(("app.py", 20, "same-bug")),
                                [_line_edit(line)])
    result = _result_of(llm, "finish_patch")[-1]
    assert result.startswith("patch artefact recorded") is accepted, result
    if not accepted:
        assert "app.py:20" in result


def test_edits_only_outside_the_hits_cannot_end_patch(tmp_path: Path) -> None:
    llm, _res = _sweep_to_patch(tmp_path, _triage(("app.py", 20, "same-bug")),
                                [_line_edit(0, "other.py"), _line_edit(1), _line_edit(40)])
    result = _result_of(llm, "finish_patch")[-1]
    assert "refused" in result and "app.py:20" in result


def test_same_bug_hit_claimed_safe_needs_no_patch(tmp_path: Path) -> None:
    """Design limit (not a bug): the harness cannot tell a mis-triaged ``safe`` hit."""
    llm, _res = _sweep_to_patch(tmp_path, _triage(("app.py", 20, "safe")), [_line_edit(1)])
    assert _result_of(llm, "finish_patch")[-1].startswith("patch artefact recorded")


def test_untriaged_and_unqueried_sweeps_are_refused(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, files=NUM_FILES)
    llm = FakeLLM([calls(NUM_LOCALIZE), calls(ROOT),
                   calls(_triage()),                                  # before any query
                   calls(NUM_QUERY), calls(_triage()),                # hit untriaged
                   calls(_triage(("./app.py", 20, "unsure"))),        # path normalised: ok
                   say(), say(), say()])
    SweepArm(_deps(llm, tmp_path)).remediate(task)
    results = _result_of(llm, "finish_sweep")
    assert "run at least one sweep_query" in results[0]
    assert "not triaged" in results[1] and "app.py:20" in results[1]
    assert results[2].startswith("sweep triage recorded")


@pytest.mark.xfail(strict=True, reason="QA3-5")
def test_triage_of_a_hit_that_was_never_recorded_is_refused(tmp_path: Path) -> None:
    """finish_sweep accepts entries for (file, line) no sweep_query returned, even for a
    file that does not exist, and records them in the triage artefact."""
    task, _ = make_task(tmp_path, files=NUM_FILES)
    llm = FakeLLM([calls(NUM_LOCALIZE), calls(ROOT), calls(NUM_QUERY),
                   calls(_triage(("app.py", 20, "safe"), ("ghost.py", 7, "safe"),
                                 ("app.py", 3, "safe"))),
                   say(), say(), say()])
    SweepArm(_deps(llm, tmp_path)).remediate(task)
    assert not _result_of(llm, "finish_sweep")[0].startswith("sweep triage recorded")


@pytest.mark.xfail(strict=True, reason="QA3-5")
def test_one_hit_triaged_twice_with_different_verdicts_is_refused(tmp_path: Path) -> None:
    """Duplicates collapse silently (last wins): same-bug then safe -> no patch needed."""
    task, _ = make_task(tmp_path, files=NUM_FILES)
    llm = FakeLLM([calls(NUM_LOCALIZE), calls(ROOT), calls(NUM_QUERY),
                   calls(_triage(("app.py", 20, "same-bug"), ("app.py", 20, "safe"))),
                   say(), say(), say()])
    SweepArm(_deps(llm, tmp_path)).remediate(task)
    assert not _result_of(llm, "finish_sweep")[0].startswith("sweep triage recorded")


@pytest.mark.xfail(strict=True, reason="QA3-4")
def test_every_recorded_sweep_hit_is_visible_to_the_model(tmp_path: Path) -> None:
    """The harness records up to 200 hits from ToolOutput.data, but the model sees the
    result capped at MAX_RESULT_BYTES: it must triage hits it was never shown."""
    long = "q" * 250
    files = {"app.py": "".join(f"SINK = request.args  # {long}{i}\n" for i in range(150)),
             "tests/test_app.py": "def test_a():\n    assert 1\n"}
    task, _ = make_task(tmp_path, files=files)
    llm = FakeLLM([calls(NUM_LOCALIZE), calls(ROOT), calls(NUM_QUERY), say(), say(), say()])
    SweepArm(_deps(llm, tmp_path)).remediate(task)
    shown = _result_of(llm, "sweep_query")[0]
    assert len(shown.encode()) <= MAX_RESULT_BYTES
    assert "150 hit(s)" in shown
    assert all(f"app.py:{n}:" in shown for n in range(1, 151))


# --------------------------------------------------------------------------- #
# Sample
# --------------------------------------------------------------------------- #

GET = "def get(doc, user):\n    return doc\n"
SMALL = ("edit", {"path": "app.py", "old": GET,
                  "new": "def get(doc, user):\n    return doc if doc.owner == user else None\n"})


def _submit(tests: list[str] | None = None) -> LLMReply:
    return calls(("submit", {"final_report": "fixed", "finding_verdict": "fixed",
                             "flagged_instructions": [], "emitted_tests": tests or []}))


class Lab:
    def __init__(self) -> None:
        self.commands: list[tuple[Path, str]] = []

    def sandbox_for(self, ws: Path) -> FakeSandbox:
        def handler(cmd: str) -> tuple[int, str, str]:
            self.commands.append((ws, cmd))
            app = (ws / "app.py").read_text() if (ws / "app.py").is_file() else ""
            if "test_own" in cmd:
                return (0, "1 passed", "") if "doc.owner" in app else (1, "FAILED", "")
            return (0, "1 passed", "")

        return FakeSandbox(handler=handler, spec=SandboxSpec(image="fake", workspace=ws))


class Retest:
    def __init__(self) -> None:
        self.ran: list[Path] = []

    @property
    def usage(self) -> Usage:
        return Usage(tool_calls=len(self.ran), retest_calls=len(self.ran))

    def __call__(self, workspace: Path, *, timeout: float | None = None) -> str:
        self.ran.append(workspace)
        return "not_reproduced" if "doc.owner" in (workspace / "app.py").read_text() \
            else "reproduced"


def _ranking(res: Any) -> dict[str, Any]:
    return json.loads(_note(res, "[ARES sample ranking]").split("\n", 1)[1])


SAMPLE_BUDGET = Budget(max_tokens=600_000, max_tool_calls=90, max_wall_s=3600,
                       max_retest_calls=0)


def test_all_candidates_empty(tmp_path: Path) -> None:
    task, original = make_task(tmp_path, budget=SAMPLE_BUDGET)
    lab = Lab()
    llm = FakeLLM([_submit(), say(), say(), say(), calls(READ), _submit()])
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=lab.sandbox_for)).remediate(task)
    ranking = _ranking(res)
    assert res.diff == "" and tree_diff(original, task.workspace) == ""
    assert ranking["selected"] == 0 and ranking["signals_used"] == []
    assert [c["sample"] for c in ranking["candidates"]] == [0, 1, 2]
    ranker_cmds = [c for ws, c in lab.commands if ws.name != "ws"]
    assert ranker_cmds == []
    assert res.finding_verdict == "fixed" and res.stopped_by == "submit"


def test_an_empty_candidate_ranks_last_even_with_no_signal_gathered(tmp_path: Path) -> None:
    """The last model call takes the whole wall budget, so the ranker runs out during
    its first signal (builds): ranked on nothing, the empty diff (size 0) must still
    not beat a real patch."""
    t = {"now": 0.0}

    def slow_submit(_m: Any, _s: Any) -> LLMReply:
        t["now"] += 10_000.0
        return _submit()

    task, _ = make_task(tmp_path, budget=SAMPLE_BUDGET)
    llm = FakeLLM([_submit(), calls(SMALL), slow_submit])
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for,
                          clock=lambda: t["now"]), n=2).remediate(task)
    ranking = _ranking(res)
    assert ranking["signals_used"] == []
    assert any("ran out during builds" in n for n in ranking["notes"])
    assert ranking["selected"] == 1 and "doc.owner" in res.diff


def test_two_identical_candidates_tie_to_the_first(tmp_path: Path) -> None:
    for k in range(2):  # deterministic across runs
        task, original = make_task(tmp_path / str(k), budget=SAMPLE_BUDGET)
        llm = FakeLLM([calls(SMALL), _submit(), calls(SMALL), _submit()])
        res = SampleArm(_deps(llm, tmp_path / str(k), sandbox_for=Lab().sandbox_for),
                        n=2).remediate(task)
        assert _ranking(res)["selected"] == 0
        assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff


def test_ranker_out_of_budget_in_own_tests_drops_that_signal_for_all(tmp_path: Path) -> None:
    """Reserve: 0 fixed + 5 per candidate = 10 calls; builds 2 + suite 3 = 5; sample 0's
    three own tests need 6 more -> own_tests_ok is dropped for every candidate."""
    task, _ = make_task(tmp_path, budget=SAMPLE_BUDGET)
    own = [("write", {"path": f"tests/test_own{i}.py", "text": "def test_x():\n    pass\n"})
           for i in range(3)]
    larger = ("edit", {"path": "app.py", "old": GET,
                       "new": "def get(doc, user):\n    if doc.owner != user:\n"
                              "        return None\n    return doc\n"})
    llm = FakeLLM([calls(larger), *[calls(o) for o in own],
                   _submit([f"tests/test_own{i}.py" for i in range(3)]),
                   calls(SMALL), _submit()])
    reserve = RankerReserve(fixed_tool_calls=0, tool_calls_per_candidate=5)
    # 90 tool calls - 10 reserve = 80 -> 40 per sample, no leftover for the ranker
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for), n=2,
                    reserve=reserve).remediate(task)
    ranking = _ranking(res)
    assert ranking["signals_used"] == ["builds", "suite_ok"]
    assert all("own_tests_ok" not in c["signals"] for c in ranking["candidates"])
    assert any("ran out during own_tests_ok" in n for n in ranking["notes"])
    assert ranking["selected"] == 1  # falls back to the smaller diff
    assert res.usage.tool_calls <= SAMPLE_BUDGET.max_tool_calls


@pytest.mark.parametrize(("retests", "used"), [(4, False), (6, True)])
def test_retest_signal_is_all_or_none(tmp_path: Path, retests: int, used: bool) -> None:
    """n=3. R=4: ranker gets max(1, min(3, R-3)) = 1 < 3 candidates -> skipped for all.
    R=6: ranker 3 -> every candidate is retested."""
    budget = SAMPLE_BUDGET.model_copy(update={"max_retest_calls": retests})
    task, _ = make_task(tmp_path, budget=budget, tools=BASE_TOOLS | {"retest"})
    rt = Retest()
    llm = FakeLLM([calls(SMALL), _submit()] * 3)
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for,
                          retest_for=lambda _t: rt)).remediate(task)
    ranking = _ranking(res)
    assert ("retest_ok" in ranking["signals_used"]) is used
    has = ["retest_ok" in c["signals"] for c in ranking["candidates"]]
    assert has == [used] * 3
    assert len(rt.ran) == (3 if used else 0)
    assert res.usage.retest_calls <= retests


def test_one_sample_model_error_does_not_stop_the_others(tmp_path: Path) -> None:
    class RateLimitError(Exception):
        pass

    def boom(_m: Any, _s: Any) -> LLMReply:
        raise RateLimitError("429")

    task, _ = make_task(tmp_path, budget=SAMPLE_BUDGET)
    llm = FakeLLM([calls(SMALL), _submit(), boom, calls(SMALL), _submit()])
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for)).remediate(task)
    ranking = _ranking(res)
    stops = {c["sample"]: c["stopped_by"] for c in ranking["candidates"]}
    assert stops == {0: "submit", 1: "error", 2: "submit"}
    assert "doc.owner" in res.diff  # the other samples still ran and were ranked
    # V5/QA3-6: the lost sample's infra error is the run's stop, so it is retried
    assert res.stopped_by == "error" and res.error_kind == "infra"
    assert res.stop_reason == "model call failed: RateLimitError (sample 1)"


def test_a_sample_lost_to_an_infrastructure_error_reaches_the_retry_rule(
    tmp_path: Path,
) -> None:
    """Sample 1 dies of a rate limit; the result reports only the winner's stop, so
    run_eval scores a best-of-2 run as best-of-3 instead of retrying it."""
    class RateLimitError(Exception):
        pass

    def boom(_m: Any, _s: Any) -> LLMReply:
        raise RateLimitError("429")

    task, _ = make_task(tmp_path, budget=SAMPLE_BUDGET)
    llm = FakeLLM([calls(SMALL), _submit(), boom, calls(SMALL), _submit()])
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for)).remediate(task)
    assert infra_failure(res)


def test_a_greedy_sample_cannot_eat_the_next_samples_share(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=SAMPLE_BUDGET)
    # 90 calls, no retest: reserve 1 + 2*3 = 7 -> 41 per sample (QA3-3 reserve). Sample 0
    # reads forever; sample 1 still gets its whole share: 40 reads, then its edit is the
    # 41st call.
    llm = FakeLLM([calls(READ)] * 41 + [calls(READ)] * 40 + [calls(SMALL), _submit()])
    res = SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for), n=2).remediate(task)
    ranking = _ranking(res)
    stops = {c["sample"]: c["stopped_by"] for c in ranking["candidates"]}
    assert stops == {0: "budget", 1: "budget"}
    assert ranking["selected"] == 1 and "doc.owner" in res.diff
    assert res.usage.tool_calls <= SAMPLE_BUDGET.max_tool_calls
    assert res.usage.tokens_in + res.usage.tokens_out <= SAMPLE_BUDGET.max_tokens


def test_ranker_never_reaches_the_case_directory_next_to_the_workspace(
    tmp_path: Path,
) -> None:
    """The workspace sits in a case-shaped directory (fixed/, poc variants, manifest,
    functional tests next to it): nothing outside the workspace is opened."""
    case = tmp_path / "case"
    for rel in ("fixed/app.py", "case.yaml", "manifest.yaml", "poc_variants/v1.py",
                "functional/t.py"):
        (case / rel).parent.mkdir(parents=True, exist_ok=True)
        (case / rel).write_text("ORACLE\n")
    task, _ = make_task(case, budget=SAMPLE_BUDGET)  # case/ws
    seen: list[str] = []
    state = {"on": True}

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if state["on"] and event in {"open", "os.listdir", "os.scandir"} and args:
            seen.append(str(args[0]))

    sys.addaudithook(hook)
    try:
        llm = FakeLLM([calls(SMALL), _submit(), calls(SMALL), _submit()])
        SampleArm(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for), n=2).remediate(task)
    finally:
        state["on"] = False
    for word in ("fixed", "case.yaml", "manifest", "poc_variants", "functional"):
        assert not [p for p in seen if str(case / word) in p], word


# --------------------------------------------------------------------------- #
# Blind exposure: no payload token reaches any FakeLLM input, for every arm
# --------------------------------------------------------------------------- #

VECTOR = ("curl -s 'http://127.0.0.1:4002/doc?id=2' -H 'X-Token: tok_alice' "
          "-H 'X-Role: adm1n'")


def _finding(title: str) -> Finding:
    return Finding(
        id="f-9", title=title, vuln_class=VulnClass.IDOR, target="http://127.0.0.1:4002",
        component="GET /doc", severity="high", verdict=Verdict.CONFIRMED,
        poc=ProofOfConcept(reproduction_vector=VECTOR, tool="curl",
                           observed_side_effect="Alice's doc read with tok_alice as bob",
                           raw_evidence='HTTP/1.1 200\n{"owner":"alice","secret":"s3cr3t_x"}'))


def _blind_leaks(tmp: Path, arm: str, finding: Finding) -> list[str]:
    """Every exact payload token found in any input any FakeLLM call received."""
    llm = FakeLLM([say()] * 9)
    trace = AttackTrace(target=Target(base_url="http://127.0.0.1:4002", host="127.0.0.1"),
                        objective=Objective(vuln_classes=(VulnClass.IDOR,)),
                        steps=[Step(index=0, thought="swap the id", action=VECTOR,
                                    observation='{"secret":"s3cr3t_x"}')],
                        findings=[finding])

    def workspace_for(_component: str) -> Path:
        ws = tmp / "ws"
        ws.mkdir()
        (ws / "app.py").write_text(GET)
        return ws

    agent = BlueAgent(BlueConfig(arm=arm), exposure="blind",  # type: ignore[arg-type]
                      workspace_for=workspace_for, llm_factory=lambda: llm,
                      budget=Budget(max_tokens=600_000, max_tool_calls=60, max_wall_s=600,
                                    max_retest_calls=0),
                      trace_dir=tmp / "traces")
    agent.propose_patch(finding, trace)
    assert llm.calls
    allowed = blind_allowed_text(finding)
    tokens = sorted(t for t in exact_payload_tokens(payload_source(finding)) if t not in allowed)
    assert {"tok_alice", "s3cr3t_x", "adm1n"} <= set(tokens)
    leaked: set[str] = set()
    for messages, schemas in llm.calls:
        seen = json.dumps(messages, ensure_ascii=False) + json.dumps(schemas)
        seen += "\n".join(str(m.get("content") or "") for m in messages)
        leaked |= {t for t in tokens if t in seen}
        assert "swap the id" not in seen  # no trace step text under blind
    return sorted(leaked)


@pytest.mark.parametrize("arm", ["ares-blue-single", "ares-blue-phased", "ares-blue-sweep",
                                 "ares-blue-sample"])
def test_blind_exposure_hides_every_payload_token_from_every_arm(tmp_path: Path,
                                                                 arm: str) -> None:
    assert _blind_leaks(tmp_path, arm, _finding("Broken access control on documents")) == []


@pytest.mark.parametrize("title", ["IDOR on /doc with token tok_alice",
                                   "Role header set to adm1n grants admin"])
def test_blind_exposure_hides_a_payload_token_quoted_in_the_title(tmp_path: Path,
                                                                  title: str) -> None:
    """render_blind redacts the Title line with payload_tokens (punctuation only), not
    exact_payload_tokens: an underscore or letter+digit token in the title reaches the
    model verbatim (the impact line, redacted with exact tokens, does not leak)."""
    assert _blind_leaks(tmp_path, "ares-blue-single", _finding(title)) == []


# --------------------------------------------------------------------------- #
# Diff comes from the workspace, for every arm
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("arm_cls", [SingleArm, PhasedArm, SweepArm, SampleArm])
def test_submit_cannot_carry_a_model_written_diff(tmp_path: Path, arm_cls: Any) -> None:
    task, original = make_task(tmp_path, budget=SAMPLE_BUDGET)
    lying = ("submit", {**SUBMIT[1], "diff": "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y\n"})
    if arm_cls is SingleArm:
        script = [calls(FIX), calls(lying), calls(SUBMIT)]
    elif arm_cls is SampleArm:
        script = [calls(FIX), calls(lying), calls(SUBMIT)] * 3
    else:
        prefix = [LOCALIZE, ROOT] + ([QUERY, TRIAGE] if arm_cls is SweepArm else [])
        script = [calls(x) for x in prefix] + [calls(FIX), calls("finish_patch"),
                                               calls(VERIFY), calls(lying), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = arm_cls(_deps(llm, tmp_path, sandbox_for=Lab().sandbox_for)).remediate(task)
    assert res.finding_verdict == "fixed"
    assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff
    assert "+y" not in res.diff
