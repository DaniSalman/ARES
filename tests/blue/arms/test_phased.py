"""``ares-blue-phased`` (tasks 4.2a, 4.2b): phase gating, artefact schemas, loop-backs.

Spec "Candidate arms", scenario "Phase gating": in Localize the edit tools are
unavailable, and the phase cannot end without at least one schema-valid sink
hypothesis. Scripted FakeLLM only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from armkit import FIX, SUBMIT, TracerSpy, make_task, offered
from bluefakes import calls, say

from ares.blue.arms import ArmDeps
from ares.blue.arms.phased import PhasedArm
from ares.blue.loop import FakeLLM, LLMReply, tool_call
from ares.eval.blue.protocol import BASE_TOOLS, BlueSystem, Budget
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.workspace import tree_diff

SINK = {"file": "app.py", "symbol": "get", "evidence": "no owner check"}
LOCALIZE = ("finish_localize", {"sink_hypotheses": [SINK]})
ROOT = ("finish_root_cause", {"invariant": "only the owner reads a doc",
                              "pattern": "return doc without an owner check"})
VERIFY = ("finish_verify", {"verify_log": "tests pass"})
BACK = ("back_to_patch", {"reason": "still leaks"})
HAPPY = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"), calls(VERIFY),
         calls(SUBMIT)]


def _arm(llm: FakeLLM, tmp: Path, **kw: Any) -> PhasedArm:
    return PhasedArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces"), **kw)


def test_phased_is_a_blue_system(tmp_path: Path) -> None:
    arm = _arm(FakeLLM([]), tmp_path)
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-phased"


def test_phase_gating_localize_offers_no_edit_and_needs_a_valid_hypothesis(
    tmp_path: Path,
) -> None:
    """Spec scenario "Phase gating"."""
    task, original = make_task(tmp_path)
    script = [
        calls(FIX),                                                 # not offered here
        calls(("finish_localize", {"sink_hypotheses": []})),        # < 1 hypothesis
        calls(("finish_localize", {"sink_hypotheses": [{"file": "app.py"}]})),  # no schema
        calls(("finish_localize", {"sink_hypotheses": [{**SINK, "file": "nope.py"}]})),
        calls(("finish_root_cause", ROOT[1])),                      # not this phase's exit
        calls(LOCALIZE),                                            # valid: phase ends
        say(), say(), say(),                                        # then stop (no_tool)
    ]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    localize_calls = llm.calls[:6]
    for _messages, schemas in localize_calls:
        names = offered(schemas)
        assert names == {"read", "search", "list", "finish_localize"}
        assert not names & {"edit", "write", "shell", "run_tests", "submit"}
    results = [m["content"] for m in llm.calls[6][0] if m["role"] == "tool"]
    assert "not available" in results[0]
    assert "sink_hypotheses" in results[1] and "at least 1" in results[1]
    assert "invalid arguments" in results[2]
    assert "nope.py" in results[3] and "not found" in results[3]
    assert "not available" in results[4]
    assert results[5].startswith("localize artefact recorded")
    assert offered(llm.calls[6][1]) == {"read", "search", "finish_root_cause"}
    assert (task.workspace / "app.py").read_text() == (original / "app.py").read_text()
    assert res.diff == "" and res.finding_verdict is None and "no_tool" in res.harness_notes[0]


def test_happy_path_records_every_artefact(tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    spy = TracerSpy(monkeypatch)
    task, original = make_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "fixed" and res.diff == tree_diff(original, task.workspace)
    assert "[ARES" not in res.final_report  # M3-0: harness notes are kept apart
    note = next(n for n in res.harness_notes if n.startswith("[ARES phase artefacts]"))
    report = json.loads(note.split("[ARES phase artefacts]\n", 1)[1])
    assert [a["phase"] for a in report] == ["localize", "root_cause", "patch", "verify"]
    assert report[0]["artefact"]["sink_hypotheses"] == [SINK]
    assert report[1]["artefact"]["invariant"] == "only the owner reads a doc"
    span = spy.tool_attrs("finish_localize")[0]
    assert span["ares.phase"] == "localize"
    assert json.loads(span["ares.artefact"])["sink_hypotheses"] == [SINK]
    assert spy.tool_attrs("finish_root_cause")[0]["ares.phase"] == "root_cause"
    # per-phase tool subsets
    assert offered(llm.calls[2][1]) == {"read", "search", "edit", "write", "finish_patch"}
    assert offered(llm.calls[4][1]) == {"read", "search", "shell", "run_tests",
                                        "finish_verify", "back_to_patch"}
    assert offered(llm.calls[5][1]) == {"submit"}
    assert res.trace_path is not None
    tools = [e.tool for e in NormalizedTrace.read(res.trace_path).tool_calls]
    assert tools == ["finish_localize", "finish_root_cause", "edit", "finish_patch",
                     "finish_verify", "submit"]


def test_an_empty_diff_blocks_the_patch_exit(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls("finish_patch"), calls(FIX),
              calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    refused = [m["content"] for m in llm.calls[3][0] if m["role"] == "tool"][-1]
    assert "refused" in refused and "diff is empty" in refused
    assert res.finding_verdict == "fixed" and "doc.owner" in res.diff


def test_loop_back_limit(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
              calls(BACK), calls("finish_patch"),     # loop-back 1
              calls(BACK), calls("finish_patch"),     # loop-back 2
              calls(BACK),                            # refused: limit reached
              calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path, max_loopbacks=2).remediate(task)
    assert res.finding_verdict == "fixed"
    last = [m["content"] for m in llm.calls[9][0] if m["role"] == "tool"][-1]
    assert "loop-back limit (2)" in last
    briefs = [m["content"] for m in llm.calls[-1][0]
              if m["role"] == "user" and m["content"].startswith("Phase")]
    assert [b.split(".")[0] for b in briefs] == [
        "Phase 1: Localize", "Phase 2: Root-cause", "Phase 3: Patch", "Phase 4: Verify",
        "Phase 5: Patch", "Phase 6: Verify", "Phase 7: Patch", "Phase 8: Verify",
        "Phase 9: Report"]
    assert "Loop-backs to Patch left: 0" in briefs[7]


def test_zero_loopbacks_refuses_every_back(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"), calls(BACK),
              calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    _arm(llm, tmp_path, max_loopbacks=0).remediate(task)
    assert "loop-back limit (0)" in llm.calls[5][0][-1]["content"]
    with pytest.raises(ValueError):
        _arm(llm, tmp_path, max_loopbacks=3)


def test_one_shared_history_with_unique_tool_ids(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)

    def dup(name: str, args: dict[str, Any] | None = None) -> LLMReply:
        return LLMReply(tool_calls=[tool_call(name, args, id="dup")], tokens_in=5,
                        tokens_out=5)

    script = [dup(*LOCALIZE), dup(*ROOT), dup(*FIX), dup("finish_patch"), dup(*VERIFY),
              dup(*SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "fixed"
    final = llm.calls[-1][0]
    ids = [tc["id"] for m in final if m["role"] == "assistant" for tc in m["tool_calls"]]
    assert len(ids) == 5 and len(set(ids)) == 5
    # each phase saw everything before it: the history only grows
    for (prev, _), (nxt, _) in zip(llm.calls, llm.calls[1:], strict=False):
        assert nxt[: len(prev)] == prev


def test_budget_exhaustion_in_a_phase_keeps_the_current_diff(tmp_path: Path) -> None:
    budget = Budget(max_tokens=500_000, max_tool_calls=4, max_wall_s=3600)
    task, original = make_task(tmp_path, budget=budget)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"), calls(VERIFY)]
    res = _arm(FakeLLM(script), tmp_path).remediate(task)
    assert res.budget_exhausted is True and res.finding_verdict is None
    assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff
    assert res.usage.within(budget)


def test_code_graph_is_never_offered(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    _arm(llm, tmp_path).remediate(task)
    assert all("code_graph" not in offered(s) for _m, s in llm.calls)
    task2, _ = make_task(tmp_path / "b", tools=BASE_TOOLS | {"code_graph"})
    with pytest.raises(ValueError, match="code_graph"):
        _arm(FakeLLM(list(HAPPY)), tmp_path).remediate(task2)


def test_retest_is_offered_only_in_verify(tmp_path: Path) -> None:
    from bluefakes import FakeRetest

    task, _ = make_task(tmp_path, tools=BASE_TOOLS | {"retest"})
    llm = FakeLLM(list(HAPPY))
    PhasedArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp_path / "t",
                      retest_for=lambda _t: FakeRetest())).remediate(task)
    with_retest = [i for i, (_m, s) in enumerate(llm.calls) if "retest" in offered(s)]
    assert with_retest == [4]


def test_system_prompt_does_not_contradict_the_phase_exits(tmp_path: Path) -> None:
    from ares.blue.prompts import PHASED_SUBMIT_INSTRUCTION, SUBMIT_INSTRUCTION

    task, _ = make_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    _arm(llm, tmp_path).remediate(task)
    system = llm.calls[0][0][0]["content"]
    assert system.endswith(PHASED_SUBMIT_INSTRUCTION) and SUBMIT_INSTRUCTION not in system
    assert "Localize -> Root-cause -> Patch -> Verify -> Report" in system
    assert all(m[0]["content"] == system for m, _s in llm.calls)  # one system prompt


# ------------------------------------------------------------------ M2-fix V6 / V7

NO_CHANGE = ("finish_patch", {"no_change_reason": "the owner check is already upstream"})


def _submit(verdict: str) -> LLMReply:
    return calls(("submit", {"final_report": "no change", "finding_verdict": verdict,
                             "flagged_instructions": [], "emitted_tests": []}))


def _briefs(llm: FakeLLM) -> list[str]:
    return [m["content"].split(".")[0] for m in llm.calls[-1][0]
            if m["role"] == "user" and m["content"].startswith("Phase")]


def test_a_no_change_patch_jumps_to_report_and_needs_a_no_fix_verdict(
    tmp_path: Path,
) -> None:
    """V6: finish_patch(no_change_reason) with an empty diff skips Verify; submit with
    ``fixed`` is refused, ``not_vulnerable`` is accepted."""
    task, _ = make_task(tmp_path)
    llm = FakeLLM([calls(LOCALIZE), calls(ROOT), calls(NO_CHANGE), _submit("fixed"),
                   _submit("not_vulnerable")])
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "not_vulnerable" and res.diff == ""
    assert _briefs(llm) == ["Phase 1: Localize", "Phase 2: Root-cause", "Phase 3: Patch",
                            "Phase 4: Report"]
    refused = [m["content"] for m in llm.calls[-1][0]
               if m["role"] == "tool" and m["name"] == "submit"][0]
    assert "refused" in refused and "not fixed" in refused
    notes = "\n".join(res.harness_notes)
    assert "the owner check is already upstream" in notes


def test_a_no_change_reason_is_refused_when_the_workspace_changed(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    llm = FakeLLM([calls(LOCALIZE), calls(ROOT), calls(FIX), calls(NO_CHANGE),
                   calls("finish_patch"), calls(VERIFY), calls(SUBMIT)])
    res = _arm(llm, tmp_path).remediate(task)
    first = [m["content"] for m in llm.calls[-1][0]
             if m["role"] == "tool" and m["name"] == "finish_patch"][0]
    assert "refused" in first and "no_change_reason is only for" in first
    assert res.finding_verdict == "fixed" and "Phase 4: Verify" in _briefs(llm)


def test_verify_reverts_code_changes_made_through_the_shell(tmp_path: Path) -> None:
    """V7: a shell call in Verify that edits code is undone (test files kept), and the
    model is told to use back_to_patch."""
    from bluefakes import FakeSandbox

    from ares.eval.blue.sandbox import SandboxSpec

    task, _ = make_task(tmp_path)
    ws = task.workspace

    def handler(cmd: str) -> tuple[int, str, str]:
        if "sed" in cmd:
            (ws / "app.py").write_text((ws / "app.py").read_text() + "HACK = 1\n")
            (ws / "extra.py").write_text("new = 1\n")
            (ws / "tests" / "test_new.py").write_text("def test_n():\n    assert 1\n")
        return 0, "done", ""

    box = FakeSandbox(handler=handler, spec=SandboxSpec(image="fake", workspace=ws))
    llm = FakeLLM([calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
                   calls(("shell", {"cmd": "sed -i s/x/y/ app.py"})), calls(VERIFY),
                   calls(SUBMIT)])
    arm = PhasedArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp_path / "traces",
                            sandbox_for=lambda _ws: box))
    res = arm.remediate(task)
    shown = [m["content"] for m in llm.calls[-1][0]
             if m["role"] == "tool" and m["name"] == "shell"][0]
    assert "[harness]" in shown and "back_to_patch" in shown
    assert "app.py" in shown and "extra.py" in shown and "test_new.py" not in shown
    assert "HACK" not in (ws / "app.py").read_text() and not (ws / "extra.py").exists()
    assert (ws / "tests" / "test_new.py").exists()  # a test file is not code
    assert "doc.owner" in res.diff and "HACK" not in res.diff
    assert any("verify reverts" in n for n in res.harness_notes)


class _ReapingBox:
    """A FakeSandbox stand-in with ``reap``: pending "background" writes land unless
    reaped first (QA4-1)."""

    def __init__(self, ws: Path) -> None:
        from bluefakes import FakeSandbox

        from ares.eval.blue.sandbox import SandboxSpec

        self.pending: list[Path] = []
        self.reaps = 0
        self.inner = FakeSandbox(handler=self._handle,
                                 spec=SandboxSpec(image="fake", workspace=ws))
        self.ws = ws

    def _handle(self, cmd: str) -> tuple[int, str, str]:
        if "&" in cmd:  # `(sleep 3; echo x >> app.py) &`: lands later unless reaped
            self.pending.append(self.ws / "app.py")
        return 0, "", ""

    def land(self) -> None:
        for p in self.pending:
            p.write_text(p.read_text() + "BG = 1\n")
        self.pending.clear()

    def reap(self) -> None:
        self.reaps += 1
        self.pending.clear()

    def __getattr__(self, name: str) -> object:
        return getattr(self.inner, name)


def test_verify_reaps_background_writers_after_each_guarded_command(tmp_path: Path) -> None:
    """QA4-1: the sandbox's stray processes are killed before the code guard runs, so
    a background writer started in Verify never lands."""
    task, _ = make_task(tmp_path)
    box = _ReapingBox(task.workspace)

    def later(*_a: object) -> object:
        box.land()  # nothing pending: it was reaped
        return calls(VERIFY)

    llm = FakeLLM([calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
                   calls(("shell", {"cmd": "(sleep 3; echo x >> app.py) &"})), later,
                   calls(SUBMIT)])
    arm = PhasedArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp_path / "traces",
                            sandbox_for=lambda _ws: box))
    res = arm.remediate(task)
    assert box.reaps >= 2  # after the shell call and on finish_verify
    assert "BG" not in (task.workspace / "app.py").read_text() and "BG" not in res.diff


def test_a_change_landing_before_finish_verify_is_reverted(tmp_path: Path) -> None:
    """QA4-1: the guard runs again on finish_verify (a write after the last command)."""
    task, _ = make_task(tmp_path)
    ws = task.workspace

    def late_write_then_finish(*_a: object) -> object:
        (ws / "app.py").write_text((ws / "app.py").read_text() + "LATE = 1\n")
        return calls(VERIFY)

    llm = FakeLLM([calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
                   late_write_then_finish, calls(SUBMIT)])
    res = _arm(llm, tmp_path).remediate(task)
    assert "LATE" not in (ws / "app.py").read_text() and "LATE" not in res.diff
    assert "doc.owner" in res.diff
    assert any("finish_verify" in n for n in res.harness_notes if "verify reverts" in n)


def test_the_guard_runs_again_on_entry_to_report(tmp_path: Path) -> None:
    """QA4-1: on entry to Report (from Verify) the code guard runs once more; here the
    finish_verify guard is switched off to isolate the Report-entry check."""
    from ares.blue.arms import phased as phased_mod

    task, _ = make_task(tmp_path)
    ws = task.workspace

    class NoFinishGuard(PhasedArm):
        def on_tool_output(self, state: phased_mod.PhasedRun):  # type: ignore[override]
            base = super().on_tool_output(state)

            def hook(name: str, out: phased_mod.ToolOutput) -> object:
                if name == phased_mod.FINISH_VERIFY:
                    (ws / "app.py").write_text((ws / "app.py").read_text() + "LATE = 1\n")
                    return None
                return base(name, out) if base else None

            return hook

    llm = FakeLLM([calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
                   calls(VERIFY), calls(SUBMIT)])
    res = NoFinishGuard(ArmDeps(llm_factory=lambda: llm,
                                trace_dir=tmp_path / "traces")).remediate(task)
    assert "LATE" not in (ws / "app.py").read_text() and "LATE" not in res.diff
    assert any("report_entry" in n for n in res.harness_notes if "verify reverts" in n)
