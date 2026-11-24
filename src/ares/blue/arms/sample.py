"""``ares-blue-sample``: N independent single runs and a deterministic ranker (task 4.4).

Design §4.4 and spec "Shared loop with budget and usage" (scenario "Samples
share one budget"), "Candidate arms" (scenario "Sample ranker uses no hidden
oracle").

Budget. Before anything is spent, the root meter is split
(:meth:`~ares.blue.loop.BudgetMeter.split`): the ``RankerReserve`` from the
``BlueConfig`` goes to the ranker, and each of the N samples gets exactly 1/N
of the rest. With the ``retest`` tool off the root meter has no retests at all.
Workspace copies and sandbox start-ups are charged (wall time) to the meter of
the part they serve. The run's usage is the root meter's: every sample plus the
ranker.

Samples. N sequential ``ares-blue-single`` conversations. Each gets its OWN
copy of the pristine code as its workspace, its own pristine copy, its own
sandbox (through ``sandbox_for``, so the evaluator counts it), its own
``ToolContext`` and ``BlueLoop`` on its carved meter, and the agent label
``sample-<i>``. They share one tracer and the run's ``RetestTool``.

Ranker. Deterministic, and it sees only what Blue may see: the pristine code,
each candidate's diff, the sandbox, ``retest`` (when enabled) and the
candidate's own emitted tests. It never reads the case manifest, PoC variants,
functional tests or the reference fix (it is never given them). Candidates
with an empty diff rank last (there is nothing to evaluate). The others are
ordered lexicographically by:

1. the diff applies (``git apply``) to a fresh pristine copy, and the changed
   files compile in the sandbox (``python -m py_compile`` / ``node --check``);
2. the workspace suite has no newly failing test (pristine run vs candidate);
3. ``retest`` says ``not_reproduced``: only if ``"retest"`` is in
   ``task.tools`` AND the ranker can retest EVERY candidate (enough retest and
   tool calls left); otherwise the signal is skipped for all of them;
4. the candidate's own emitted tests fail on the pristine code and pass on the
   candidate;
5. the smaller diff (changed lines), then the sample order.

Sandboxes: the ranker starts its sandboxes through ``ranker_sandbox_for`` (the
evaluator's tagged factory), so its write and egress denials are recorded in
the run record's ``ranker_*`` fields, apart from the samples'. The run's other
counters (``protected_write_attempts``, ``scope_violation_attempts``,
``edit_refusals``, tool calls) SUM over the N samples (M2-fix V9).

Retest signal at the reference budget (M2-fix V8): with ``max_retest_calls``
R = 5 and N = 3 the ranker gets ``max(1, min(N, R - N))`` = 2 retests, fewer
than N, so the "retest every candidate" rule always skips the signal; with
retest off (the dev screen) there are none. The signal is therefore inert at
R = 5, N = 3; N stays 3 (design §4.4).

Signals are gathered signal by signal for all candidates. Every build, suite
run, retest and test run is one tool call charged to the ranker's meter (with
its wall time). If the ranker's budget runs out during a signal, that signal is
dropped for every candidate and the ranking falls back to the signals gathered
so far, then diff size.

The winner's changed files are applied to ``task.workspace``. ``trace_path`` is
the SELECTED sample's trace (localisation metrics, ``loc_*@1`` and
``steps_to_sink``, read the selected candidate); the merged trace of every
sample and the ranker is written next to it (``<trace>.all.jsonl``), with the
agent labels kept.
"""

from __future__ import annotations

import shlex
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from ares.blue.arms.base import (
    ArmDeps,
    RunParts,
    artefact_note,
    converse,
    export_trace,
    open_run,
    retest_runner,
    scratch_dir,
    stop_note,
    trace_file,
)
from ares.blue.config import RankerReserve
from ares.blue.loop import BudgetExhausted, BudgetMeter, LoopOutcome, ToolOutput
from ares.blue.tools import RetestRunner, ToolContext, ToolCounters, remediation_result
from ares.blue.tools.exec import suite_command
from ares.blue.tools.retest import FATAL
from ares.blue.tools.submit import Submission, workspace_diff
from ares.blue.tracing import RunTracer
from ares.eval.blue import safefs
from ares.eval.blue.diffs import DiffParseError, parse_diff
from ares.eval.blue.oracles import parse_failures
from ares.eval.blue.protocol import RemediationResult, RemediationTask, Usage
from ares.eval.blue.sandbox import Sandbox
from ares.eval.blue.workspace import SKIP_DIRS, apply_diff, copy_tree
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner

NAME = "ares-blue-sample"
DEFAULT_N = 3
RANKER = "ranker"
STEP_TIMEOUT_S = 300.0
SIGNALS = ("builds", "suite_ok", "retest_ok", "own_tests_ok")
PY = (".py",)
JS = (".js", ".mjs", ".cjs")


def local_runner() -> GuardedRunner:
    """A runner for local-only processes (``git apply`` on a scratch copy)."""
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


@dataclass
class Candidate:
    index: int
    workspace: Path
    outcome: LoopOutcome
    counters: ToolCounters
    diff: str = ""
    skipped: tuple[str, ...] = ()
    signals: dict[str, bool] = field(default_factory=dict)
    build: Path | None = None
    box: Sandbox | None = None

    @property
    def submission(self) -> Submission | None:
        data = self.outcome.exit_data
        return data if isinstance(data, Submission) else None

    @property
    def size(self) -> int:
        try:
            return sum(p.lines_changed for p in parse_diff(self.diff)) if self.diff else 0
        except DiffParseError:
            return len(self.diff.splitlines())


class _RankerOutOfBudget(Exception):
    pass


class Ranker:
    """The deterministic ranker; every action is one tool call on ``meter``."""

    def __init__(self, task: RemediationTask, deps: ArmDeps, meter: BudgetMeter,
                 tracer: RunTracer, pristine: Path, scratch: Path,
                 retest: RetestRunner | None, git: GuardedRunner) -> None:
        self.task, self.deps, self.meter, self.tracer = task, deps, meter, tracer
        self.pristine, self.scratch, self.retest, self.git = pristine, scratch, retest, git
        self.boxes: list[Sandbox] = []
        self.base: Path | None = None  # a pristine build (suite baseline, own tests)
        self.base_box: Sandbox | None = None
        self.gathered: list[str] = []
        self.notes: list[str] = []

    # -- metering -------------------------------------------------------------------

    def charged_call(self, tool: str, kind: str, fn: Callable[[], Any],
                     **attrs: str | int | float | bool) -> Any:
        """Run ``fn`` as one ranker tool call: budget-checked, charged and traced."""
        try:
            self.meter.require(tool_calls=1)
        except BudgetExhausted as exc:
            raise _RankerOutOfBudget(str(exc)) from exc
        if self.meter.remaining().wall_s <= 0:
            raise _RankerOutOfBudget("wall-time budget exhausted")
        self.meter.charge(Usage(tool_calls=1))
        start = self.meter.clock()
        with self.tracer.tool_call(agent=RANKER, tool=tool, kind=kind) as span:
            try:
                value = fn()
            finally:
                self.meter.charge(Usage(wall_s=max(0.0, self.meter.clock() - start)))
            span.finish(dict(attrs), ToolOutput(text="", attributes={"ares.ranker": tool}),
                        None)
        return value

    def _timeout(self) -> float:
        return max(1.0, min(STEP_TIMEOUT_S, self.meter.remaining().wall_s))

    def _sandbox(self, build: Path) -> Sandbox | None:
        factory = self.deps.ranker_sandbox_for or self.deps.sandbox_for
        if factory is None:
            return None
        start = self.meter.clock()
        box = factory(build)  # V9: the evaluator tags the ranker's sandboxes
        self.meter.charge(Usage(wall_s=max(0.0, self.meter.clock() - start)))
        self.boxes.append(box)
        return box

    def _copy(self, dest: Path) -> Path:
        start = self.meter.clock()
        out = copy_tree(self.pristine, dest, skip=SKIP_DIRS)
        self.meter.charge(Usage(wall_s=max(0.0, self.meter.clock() - start)))
        return out

    def _run(self, box: Sandbox, cmd: str) -> tuple[int, str]:
        res = box.exec(["bash", "-lc", cmd], timeout=self._timeout())
        return (124 if res.timed_out else res.returncode), res.stdout + res.stderr

    # -- signals --------------------------------------------------------------------

    def rank(self, cands: list[Candidate]) -> list[Candidate]:
        live = [c for c in cands if c.diff]
        steps: list[tuple[str, Callable[[list[Candidate]], bool]]] = [
            ("builds", self._builds), ("suite_ok", self._suite), ("retest_ok", self._retest),
            ("own_tests_ok", self._own_tests)]
        try:
            for name, step in steps:
                if not live:
                    break
                try:
                    used = step(live)
                except _RankerOutOfBudget as exc:
                    for c in live:
                        c.signals.pop(name, None)
                    self.notes.append(f"ranker budget ran out during {name} ({exc}); ranked "
                                      f"on {self.gathered or ['diff size']} then diff size")
                    break
                if used:
                    self.gathered.append(name)
        finally:
            for box in self.boxes:
                box.stop()

        def key(c: Candidate) -> tuple[Any, ...]:
            flags = tuple(not c.signals.get(s, False) for s in self.gathered)
            return (not c.diff, *flags, c.size, c.index)

        return sorted(cands, key=key)

    def _builds(self, live: list[Candidate]) -> bool:
        for c in live:
            self.charged_call("build", "shell", partial(self._build, c), sample=c.index)
        return True

    def _build(self, c: Candidate) -> None:
        build = self._copy(self.scratch / f"build-{c.index}")
        c.build = build
        if not apply_diff(self.git, build, c.diff):
            c.signals["builds"] = False
            return
        c.box = self._sandbox(build)
        cmds = []
        files = [p.new_path for p in parse_diff(c.diff) if p.new_path]
        py = [shlex.quote(f) for f in files if f.endswith(PY)]
        if py:
            cmds.append("PYTHONDONTWRITEBYTECODE=1 python -m py_compile " + " ".join(py))
        cmds += [f"node --check {shlex.quote(f)}" for f in files if f.endswith(JS)]
        if not cmds or c.box is None:
            c.signals["builds"] = True  # applies; nothing to compile (or no sandbox)
            return
        rc, _ = self._run(c.box, " && ".join(cmds))
        c.signals["builds"] = rc == 0

    def _suite(self, live: list[Candidate]) -> bool:
        if self.deps.sandbox_for is None:
            self.notes.append("suite signal skipped: no sandbox")
            return False
        try:
            cmd = suite_command(self.pristine, "")
        except Exception:  # noqa: BLE001 - no test runner detected: skip the signal
            self.notes.append("suite signal skipped: no test runner detected")
            return False
        base = self._copy(self.scratch / "pristine-build")
        box = self._sandbox(base)
        if box is None:
            return False
        self.base, self.base_box = base, box
        before = self.charged_call("run_tests", "run_tests",
                                   partial(self._failures, box, cmd), sample=-1)
        for c in live:
            if not c.signals.get("builds") or c.box is None:
                c.signals["suite_ok"] = False
                continue
            after = self.charged_call("run_tests", "run_tests",
                                      partial(self._failures, c.box, cmd), sample=c.index)
            c.signals["suite_ok"] = not (after - before)
        return True

    def _retest(self, live: list[Candidate]) -> bool:
        if "retest" not in self.task.tools or self.retest is None:
            return False
        rem = self.meter.remaining()
        if rem.retest_calls < len(live) or rem.tool_calls < len(live):
            self.notes.append(f"retest signal skipped: cannot retest all {len(live)} "
                              f"candidates ({rem.retest_calls} retest(s) left)")
            return False
        runner = self.retest
        for c in live:
            if c.build is None:
                c.signals["retest_ok"] = False
                continue
            verdict = self.charged_call("retest", "retest",
                                        partial(self._one_retest, runner, c.build),
                                        sample=c.index)
            c.signals["retest_ok"] = verdict == "not_reproduced"
        return True

    def _one_retest(self, runner: RetestRunner, build: Path) -> str:
        before = runner.usage.retest_calls
        try:
            return str(runner(build, timeout=self._timeout()))
        except FATAL:
            raise
        except Exception:  # noqa: BLE001 - a harness failure is never "not_reproduced"
            return "inconclusive"
        finally:
            ran = runner.usage.retest_calls - before
            if ran > 0:
                self.meter.charge(Usage(retest_calls=ran))

    def _own_tests(self, live: list[Candidate]) -> bool:
        if self.deps.sandbox_for is None:
            return False
        if self.base is None:
            self.base = self._copy(self.scratch / "pristine-build")
        if self.base_box is None:
            self.base_box = self._sandbox(self.base)
        base, base_box = self.base, self.base_box
        if base_box is None:
            return False
        for c in live:
            sub = c.submission
            tests = list(sub.emitted_tests) if sub else []
            if not tests or not c.signals.get("builds") or c.box is None or c.build is None:
                c.signals["own_tests_ok"] = False
                continue
            ok = True
            for rel in tests:
                passes = self.charged_call("own_test", "run_tests",
                                           partial(self._passes, c.box, rel),
                                           sample=c.index, side="candidate")
                fails = self.charged_call("own_test", "run_tests",
                                          partial(self._on_pristine, base, base_box, c.build,
                                                  rel),
                                          sample=c.index, side="pristine")
                ok = ok and passes and fails
            c.signals["own_tests_ok"] = ok
        return True

    def _failures(self, box: Sandbox, cmd: str) -> frozenset[str]:
        rc, out = self._run(box, cmd)
        return parse_failures(rc, out)

    def _passes(self, box: Sandbox, rel: str) -> bool:
        return self._run(box, _test_cmd(rel))[0] == 0

    def _on_pristine(self, base: Path, box: Sandbox, build: Path, rel: str) -> bool:
        """True if the test (copied from the candidate) FAILS on the pristine code."""
        target, source = base / rel, build / rel
        saved = target.read_bytes() if target.is_file() else None
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        try:
            return self._run(box, _test_cmd(rel))[0] != 0
        finally:
            if saved is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(saved)


def _test_cmd(rel: str) -> str:
    q = shlex.quote(rel)
    if rel.endswith(PY):
        return f"PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider {q}"
    if rel.endswith(JS):
        return f"node --test {q}"
    return f"bash {q}"


def apply_files(source: Path, dest: Path, diff: str) -> None:
    """Make every file ``diff`` touches in ``dest`` equal to ``source`` (or delete it)."""
    # N1: both trees are arm-written; read and write without following symlinks.
    for patch in parse_diff(diff) if diff else ():
        if patch.old_path and patch.old_path != patch.new_path:
            safefs.remove(dest, patch.old_path)
        if patch.new_path:
            safefs.copy_file(source, dest, patch.new_path)


def _lost(c: Candidate) -> bool:
    """A sample lost to an infrastructure or configuration error (V5/QA3-6, N17)."""
    return c.outcome.stopped_by == "error" and c.outcome.error_kind in ("infra", "config")


class SampleArm:
    """The sample arm (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME

    def __init__(self, deps: ArmDeps, *, n: int = DEFAULT_N,
                 reserve: RankerReserve | None = None,
                 git_runner: GuardedRunner | None = None) -> None:
        if n < 1:
            raise ValueError(f"n must be at least 1, got {n}")
        self.deps, self.n = deps, n
        self.reserve = reserve if reserve is not None else RankerReserve()
        self.git_runner = git_runner

    def remediate(self, task: RemediationTask) -> RemediationResult:
        deps, n = self.deps, self.n
        budget = task.budget if "retest" in task.tools else \
            task.budget.model_copy(update={"max_retest_calls": 0})
        root = BudgetMeter(budget, clock=deps.clock)
        ranker_meter, sample_meters = root.split(self.reserve.allowance(budget, n), n,
                                                 ranker_runs=True)
        tracer = RunTracer()
        retest = retest_runner(task, deps)
        llm = deps.llm_factory()
        with scratch_dir(f"{NAME}-") as scratch:
            t0 = root.clock()
            pristine = copy_tree(task.workspace, scratch / "pristine", skip=SKIP_DIRS)
            ranker_meter.charge(Usage(wall_s=max(0.0, root.clock() - t0)))
            cands: list[Candidate] = []
            try:
                for i, meter in enumerate(sample_meters):
                    cands.append(self._sample(i, task, meter, pristine, scratch, tracer,
                                              retest, llm))
                    if _lost(cands[-1]):
                        # N17: stop at once (no further samples, no ranker) so the
                        # evaluator retries the whole run without paying for the rest.
                        return self._lost_run(task, root, tracer, cands[-1], len(cands))
                ranker = Ranker(task, deps, ranker_meter, tracer, pristine, scratch, retest,
                                self.git_runner or local_runner())
                order = ranker.rank(cands)
                win = order[0]
                apply_files(win.workspace, task.workspace, win.diff)
                ctx = ToolContext(workspace=task.workspace, pristine=pristine, task=task,
                                  meter=root, tracer=tracer)
                path = trace_file(deps, task, NAME)
                run_id = f"{task.case_id}:{NAME}"
                export_trace(path, [tracer], run_id, NAME, agents=[f"sample-{win.index}"])
                export_trace(path.with_suffix(".all.jsonl"), [tracer], run_id, NAME)
                result = remediation_result(
                    ctx, win.submission, usage=root.usage,
                    counters=ToolCounters.summed([c.counters for c in cands]),
                    budget_exhausted=win.outcome.stopped_by == "budget", trace_path=path)
                ranking = [{"sample": c.index, "diff_lines": c.size, "signals": dict(c.signals),
                            "stopped_by": c.outcome.stopped_by} for c in order]
                notes = [stop_note(win.outcome),
                         artefact_note("sample ranking", {
                             "selected": win.index, "signals_used": ranker.gathered,
                             "notes": ranker.notes, "candidates": ranking,
                             "merged_trace": path.with_suffix(".all.jsonl").name})]
                stop = {"stopped_by": win.outcome.stopped_by, "stop_reason": win.outcome.reason,
                        "error_kind": win.outcome.error_kind}
                # V5/QA3-6: a sample lost to an infrastructure or configuration error
                # makes the whole run that error, so the evaluator retries (or aborts)
                # instead of scoring a best-of-(N-1) run as best-of-N.
                lost = next((c for c in cands if c.outcome.stopped_by == "error"
                             and c.outcome.error_kind in ("infra", "config")), None)
                if lost is not None:
                    stop = {"stopped_by": "error", "error_kind": lost.outcome.error_kind,
                            "stop_reason": f"{lost.outcome.reason} (sample {lost.index})"}
                return result.model_copy(update={"harness_notes": tuple(n for n in notes if n),
                                                 **stop})
            finally:
                tracer.shutdown()

    def _lost_run(self, task: RemediationTask, root: BudgetMeter, tracer: RunTracer,
                  lost: Candidate, done: int) -> RemediationResult:
        path = trace_file(self.deps, task, NAME)
        export_trace(path, [tracer], f"{task.case_id}:{NAME}", NAME)
        note = artefact_note("sample stopped early", {
            "sample": lost.index, "samples_run": done, "of": self.n,
            "error_kind": lost.outcome.error_kind})
        return RemediationResult(
            diff="", usage=root.usage, trace_path=path, stopped_by="error",
            error_kind=lost.outcome.error_kind,
            stop_reason=f"{lost.outcome.reason} (sample {lost.index})",
            harness_notes=(note,))

    def _sample(self, i: int, task: RemediationTask, meter: BudgetMeter, pristine: Path,
                scratch: Path, tracer: RunTracer, retest: RetestRunner | None,
                llm: Any) -> Candidate:
        start = meter.clock()
        ws = copy_tree(pristine, scratch / f"sample-{i}" / "ws", skip=SKIP_DIRS)
        own_pristine = copy_tree(pristine, scratch / f"sample-{i}" / "pristine", skip=SKIP_DIRS)
        meter.charge(Usage(wall_s=max(0.0, meter.clock() - start)))
        sub_task = task.model_copy(update={"workspace": ws})
        run: RunParts = open_run(sub_task, self.deps, llm=llm, meter=meter,
                                 pristine=own_pristine, retest=retest, agent=f"sample-{i}",
                                 tracer=tracer)
        try:
            outcome = converse(run, self.deps)
        finally:
            run.close()
        diff, skipped = workspace_diff(run.ctx)
        return Candidate(i, ws, outcome, run.ctx.counters, diff, skipped)


__all__ = ["NAME", "SIGNALS", "Candidate", "Ranker", "SampleArm", "apply_files"]
