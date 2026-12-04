"""``ares-blue-phased``: one agent, one context, enforced phases (tasks 4.2a, 4.2b).

Design §4.2. One conversation runs through the phases on ONE
:class:`~ares.blue.loop.BlueLoop`: each phase is a ``BlueLoop.run`` that
continues the previous phase's ``LoopOutcome.messages``, so the history (and the
tool-call ids) are shared. A phase offers only its tools and ends only through
its exit tool, whose arguments model is the phase's artefact schema; invalid
arguments come back as an error and the phase goes on.

============  =====================================  ===============================
Phase         Tools                                  Exit
============  =====================================  ===============================
Localize      read, search, list                     ``finish_localize`` (>= 1 sink
                                                     hypothesis: file, symbol,
                                                     evidence; the file must exist)
Root-cause    read, search                           ``finish_root_cause``
                                                     (invariant, pattern)
Patch         read, search, edit, write              ``finish_patch`` (refused while
                                                     the workspace diff is empty,
                                                     unless ``no_change_reason``)
Verify        read, search, shell, run_tests,        ``finish_verify(verify_log)`` or
              [retest]                               ``back_to_patch(reason)``, at
                                                     most ``max_loopbacks`` (<= 2)
                                                     times
Report        (none)                                 ``submit``
============  =====================================  ===============================

Verify does not offer ``edit``/``write``: changing the code means going back to
Patch, which is what the loop-back limit bounds. ``shell`` could still write, so
after every ``shell`` or ``run_tests`` call in Verify the harness compares the
workspace with its state at the start of Verify (test files and build/test
artefacts excluded), reverts any code change and tells the model to use
``back_to_patch`` (M2-fix V7; recorded as ``verify reverts``).

``finish_patch(no_change_reason)`` with an empty diff (M2-fix V6) ends Patch
without a change and jumps straight to Report; the report's ``finding_verdict``
must then be ``not_vulnerable`` or ``unable_to_fix`` (``submit`` with ``fixed``
is refused). With a non-empty diff a ``no_change_reason`` is refused.

``code_graph`` is not built, so it is never offered (the toolkit refuses a task
that enables it).

Every exit artefact is recorded on its tool span (``ares.phase``,
``ares.artefact``) and listed in ``harness_notes``. A phase that stops on the
budget, a model error or replies without tool calls ends the run with the
current workspace diff (``budget_exhausted`` set by the budget only).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.arms.base import (
    ArmDeps,
    artefact_note,
    exit_output,
    export_trace,
    finish_result,
    first_message,
    json_attr,
    open_run,
    retest_runner,
    scratch_dir,
    snapshot,
    trace_file,
)
from ares.blue.loop import (
    SUBMIT,
    BlueTool,
    BudgetMeter,
    LoopOutcome,
    ToolError,
    ToolOutput,
    ToolOutputHook,
)
from ares.blue.prompts import PHASED_SUBMIT_INSTRUCTION, system_prompt
from ares.blue.tools.base import ToolContext
from ares.blue.tools.submit import workspace_diff
from ares.eval.blue import safefs
from ares.eval.blue.diffs import parse_diff
from ares.eval.blue.protocol import RemediationResult, RemediationTask
from ares.eval.blue.tamper import is_test_path
from ares.eval.blue.workspace import SKIP_DIRS, copy_tree, skipped_path, workspace_tree_diff

NAME = "ares-blue-phased"
MAX_LOOPBACKS = 2

FINISH_LOCALIZE = "finish_localize"
FINISH_ROOT_CAUSE = "finish_root_cause"
FINISH_PATCH = "finish_patch"
FINISH_VERIFY = "finish_verify"
BACK_TO_PATCH = "back_to_patch"
NO_CHANGE_VERDICTS = ("not_vulnerable", "unable_to_fix")
VERIFY_GUARDED = ("shell", "run_tests")  # the Verify tools that can write


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SinkHypothesis(_Args):
    file: str = Field(min_length=1, description="Workspace-relative file of the sink.")
    symbol: str = Field(min_length=1, description="Function, method or route handler.")
    evidence: str = Field(min_length=1, description="Why this is where the bug is.")


class FinishLocalizeArgs(_Args):
    sink_hypotheses: list[SinkHypothesis] = Field(
        min_length=1, description="At least one hypothesis of where the vulnerability is.")


class FinishRootCauseArgs(_Args):
    invariant: str = Field(min_length=1, description="What must hold for the code to be safe.")
    pattern: str = Field(min_length=1, description="How a violation looks in the code.")


class FinishPatchArgs(_Args):
    no_change_reason: str | None = Field(
        None, min_length=1,
        description="Only if no code change is right (the code is not vulnerable, or "
                    "you cannot fix it): why. Patch then ends with no change, the run "
                    "goes straight to Report, and the verdict must be not_vulnerable or "
                    "unable_to_fix.")


class FinishVerifyArgs(_Args):
    verify_log: str = Field(min_length=1, description="What you ran and what it showed.")


class BackToPatchArgs(_Args):
    reason: str = Field(min_length=1, description="What verification showed is still wrong.")


@dataclass(frozen=True)
class Phase:
    name: str
    title: str
    tools: tuple[str, ...]
    exits: tuple[str, ...]
    goal: str


READ_TOOLS = ("read", "search")
PHASES: dict[str, Phase] = {p.name: p for p in (
    Phase("localize", "Localize", ("read", "search", "list"), (FINISH_LOCALIZE,),
          "Find where the reported vulnerability is. Do not change any file yet."),
    Phase("root_cause", "Root-cause", READ_TOOLS, (FINISH_ROOT_CAUSE,),
          "State the invariant the code must keep and the code pattern that breaks it."),
    Phase("patch", "Patch", (*READ_TOOLS, "edit", "write"), (FINISH_PATCH,),
          "Make the smallest correct change that restores the invariant. If no change "
          "is right, call finish_patch with no_change_reason instead."),
    Phase("verify", "Verify", (*READ_TOOLS, "shell", "run_tests", "retest"),
          (FINISH_VERIFY, BACK_TO_PATCH),
          "Check the patch: run the tests (and retest, if offered). If it is wrong, go "
          "back to Patch with the reason."),
    Phase("report", "Report", (), (SUBMIT,),
          "Submit your structured report."),
)}

WORKFLOW = (
    "This run is split into phases: {phases}. Each phase offers only some tools and "
    "ends only when you call its exit tool with the required artefact. The user "
    "message at the start of each phase names its tools and its exit. Edits are "
    "possible only in the Patch phase; from Verify you may go back to Patch at most "
    "{loopbacks} time(s)."
)


@dataclass
class PhasedRun:
    """One run's phase state (an arm instance is reused across runs)."""

    max_loopbacks: int
    loopbacks: int = 0
    artefacts: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)  # subclass state (sweep)
    phase: str = ""  # the current phase
    workspace: Path | None = None
    scratch: Path | None = None  # where the Verify snapshots go
    verify_base: Path | None = None  # the workspace at the start of the current Verify
    verify_entries: int = 0
    no_change_reason: str | None = None  # V6: Patch ended without a change
    verify_reverts: list[dict[str, Any]] = field(default_factory=list)  # V7
    sandbox: Any = None  # the arm's sandbox (QA4-1: its stray processes are reaped)


class PhasedArm:
    """The phased arm (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    phase_order: tuple[str, ...] = ("localize", "root_cause", "patch", "verify", "report")

    def __init__(self, deps: ArmDeps, *, max_loopbacks: int = MAX_LOOPBACKS) -> None:
        if not 0 <= max_loopbacks <= MAX_LOOPBACKS:
            raise ValueError(f"max_loopbacks must be 0..{MAX_LOOPBACKS}, got {max_loopbacks}")
        self.deps = deps
        self.max_loopbacks = max_loopbacks

    # -- hooks for ares-blue-sweep ------------------------------------------------

    def phases(self) -> dict[str, Phase]:
        return PHASES

    def phase_tools(self, ctx: ToolContext, state: PhasedRun) -> list[BlueTool]:
        """The phase exit tools (bound to ``ctx`` by :func:`open_run`)."""
        return [
            _exit(FINISH_LOCALIZE, "End Localize with your sink hypotheses.",
                  FinishLocalizeArgs, lambda a: self._localize(ctx, a)),
            _exit(FINISH_ROOT_CAUSE, "End Root-cause with the invariant and the pattern.",
                  FinishRootCauseArgs, lambda a: _artefact("root_cause", a.model_dump())),
            _exit(FINISH_PATCH, "End Patch (refused while the workspace diff is empty, "
                  "unless you give no_change_reason).",
                  FinishPatchArgs, lambda a: self._patch(ctx, state, a)),
            _exit(FINISH_VERIFY, "End Verify with what you ran and what it showed.",
                  FinishVerifyArgs, lambda a: _artefact("verify", a.model_dump())),
            _exit(BACK_TO_PATCH, "Go back to Patch (limited number of times).",
                  BackToPatchArgs, lambda a: self._back(state, a)),
        ]

    def patch_problems(self, ctx: ToolContext, state: PhasedRun,
                       args: FinishPatchArgs | None = None) -> list[str]:
        """Why Patch may not end yet (empty: it may)."""
        diff, skipped = workspace_diff(ctx)
        if not diff:
            more = f" (only binary changes: {', '.join(skipped)})" if skipped else ""
            return [f"the workspace diff is empty{more}; change the code first, or give "
                    "no_change_reason if no change is right"]
        return []

    def on_tool_output(self, state: PhasedRun) -> ToolOutputHook | None:
        """The loop's tool-output hook: the Verify code guard (V7) and the no-change
        verdict rule (V6)."""

        def guard(name: str, out: ToolOutput) -> ToolOutput | None:
            if name == SUBMIT and state.no_change_reason is not None:
                verdict = getattr(out.data, "finding_verdict", None)
                if verdict not in NO_CHANGE_VERDICTS:
                    raise ToolError(
                        f"refused: Patch ended with no change ({FINISH_PATCH} "
                        f"no_change_reason), so the verdict must be one of "
                        f"{', '.join(NO_CHANGE_VERDICTS)}, not {verdict}")
            # QA4-1: also on finish_verify, so a change landing after the last
            # guarded command (a background writer) is still caught.
            if state.phase == "verify" and name in (*VERIFY_GUARDED, FINISH_VERIFY):
                return self._revert_code_changes(state, name, out)
            return None

        return guard

    def report_notes(self, state: PhasedRun) -> list[str]:
        notes = [artefact_note("phase artefacts", state.artefacts)] if state.artefacts else []
        if state.verify_reverts:
            notes.append(artefact_note("verify reverts", state.verify_reverts))
        return notes

    def _revert_code_changes(self, state: PhasedRun, name: str,
                             out: ToolOutput) -> ToolOutput | None:
        """V7: undo code changes made in Verify (test files and artefacts excluded)."""
        if state.verify_base is None or state.workspace is None:
            return None
        reap(state.sandbox)  # QA4-1: no background process may write after the check
        changed = code_changes(state.verify_base, state.workspace)
        if not changed:
            return None
        failed = restore(state.verify_base, state.workspace, changed)
        state.verify_reverts.append({"tool": name, "files": changed, "failed": failed})
        note = (f"\n\n[harness] This {name} call changed code file(s) "
                f"{', '.join(changed[:10])}{' ...' if len(changed) > 10 else ''}. Verify may "
                "not change code: the change was reverted to the start of Verify. To change "
                f"the code, call {BACK_TO_PATCH} with the reason.")
        if failed:
            note += f" Could not revert: {', '.join(failed)}."
        return replace(out, text=out.text + note,
                       attributes={**out.attributes, "ares.verify_reverted": json_attr(changed)})

    # -- exits ----------------------------------------------------------------------

    def _localize(self, ctx: ToolContext, args: FinishLocalizeArgs) -> ToolOutput:
        missing, sinks = [], []
        for h in args.sink_hypotheses:
            try:
                target, rel = ctx.resolve(h.file)
            except ToolError as exc:
                missing.append(f"{h.file} ({exc})")
                continue
            if not target.is_file():
                missing.append(f"{h.file} (no such file)")
            sinks.append({**h.model_dump(), "file": rel})
        if missing:
            raise ToolError("every sink hypothesis must name a workspace file; not found: "
                            + "; ".join(missing))
        return _artefact("localize", {"sink_hypotheses": sinks})

    def _patch(self, ctx: ToolContext, state: PhasedRun, args: FinishPatchArgs) -> ToolOutput:
        diff, skipped = workspace_diff(ctx)
        if args.no_change_reason is not None:
            if diff or skipped:
                raise ToolError("refused: no_change_reason is only for a Patch that changes "
                                "nothing, and the workspace has changes; revert them or call "
                                f"{FINISH_PATCH} without no_change_reason")
            state.no_change_reason = args.no_change_reason
            return _artefact("patch", {"diff_lines": 0,
                                       "no_change_reason": args.no_change_reason})
        problems = self.patch_problems(ctx, state, args)
        if problems:
            raise ToolError("refused: Patch cannot end yet: " + "; ".join(problems))
        return _artefact("patch", {"diff_lines": diff.count("\n"),
                                   **self.patch_artefact(state, args)})

    def patch_artefact(self, state: PhasedRun, args: FinishPatchArgs) -> dict[str, Any]:
        """Extra fields of the Patch artefact (sweep: the resolutions)."""
        return {}

    def _back(self, state: PhasedRun, args: BackToPatchArgs) -> ToolOutput:
        if state.loopbacks >= state.max_loopbacks:
            raise ToolError(f"refused: the loop-back limit ({state.max_loopbacks}) is reached; "
                            f"call {FINISH_VERIFY}")
        state.loopbacks += 1
        return _artefact("back_to_patch", {**args.model_dump(), "loopback": state.loopbacks})

    # -- the run --------------------------------------------------------------------

    def remediate(self, task: RemediationTask) -> RemediationResult:
        deps = self.deps
        state = PhasedRun(max_loopbacks=self.max_loopbacks)
        phases = self.phases()
        with scratch_dir(f"{self.name}-") as scratch:
            pristine = snapshot(task.workspace, scratch)
            state.workspace, state.scratch = task.workspace, scratch
            meter = BudgetMeter(task.budget, clock=deps.clock)
            run = open_run(task, deps, llm=deps.llm_factory(), meter=meter, pristine=pristine,
                           retest=retest_runner(task, deps),
                           extra_tools=lambda ctx: self.phase_tools(ctx, state),
                           on_tool_output=self.on_tool_output(state))
            state.sandbox = run.ctx.sandbox
            try:
                titles = " -> ".join(phases[p].title for p in self.phase_order)
                workflow = WORKFLOW.format(phases=titles, loopbacks=state.max_loopbacks)
                visible = [n for p in self.phase_order for n in (*phases[p].tools,
                                                                 *phases[p].exits)
                           if n in run.tools]
                system = system_prompt(task, deps.comment_policy, visible, workflow,
                                       PHASED_SUBMIT_INSTRUCTION)
                messages: list[dict[str, Any]] = [
                    {"role": "user", "content": first_message(run.ctx)}]
                outcome = self._drive(run.loop, run.tools, system, messages, phases, state)
                path = trace_file(deps, task, self.name)
                export_trace(path, [run.tracer], run_id=f"{task.case_id}:{self.name}",
                             arm=self.name)
                return finish_result(run.ctx, outcome, usage=meter.usage, trace_path=path,
                                     notes=self.report_notes(state))
            finally:
                run.close()
                run.tracer.shutdown()

    def _drive(self, loop: Any, tools: dict[str, BlueTool], system: str,
               messages: list[dict[str, Any]], phases: dict[str, Phase],
               state: PhasedRun) -> LoopOutcome:
        order = list(self.phase_order)
        i, number = 0, 0
        while True:
            phase = phases[order[i]]
            number += 1
            previous, state.phase = state.phase, phase.name
            if phase.name == "report" and previous == "verify":
                # QA4-1: the code guard once more on entry to Report (after reaping)
                self._revert_code_changes(state, "report_entry", ToolOutput(text=""))
            if phase.name == "verify" and state.workspace is not None \
                    and state.scratch is not None:
                state.verify_entries += 1  # V7: the code state Verify must keep
                state.verify_base = copy_tree(
                    state.workspace, state.scratch / f"verify-{state.verify_entries}",
                    skip=SKIP_DIRS)
            allowed = [n for n in phase.tools if n in tools]
            messages = [*messages, {"role": "user",
                                    "content": _brief(phase, allowed, state, number)}]
            outcome: LoopOutcome = loop.run(system, messages, allowed, phase.exits)
            messages = outcome.messages
            if outcome.stopped_by != "phase_exit":
                return outcome  # submit (Report), or budget / error / no_tool: stop here
            data = outcome.exit_data if isinstance(outcome.exit_data, dict) else {}
            state.artefacts.append({"phase": phase.name, "exit": outcome.exit_tool,
                                    "artefact": data.get("artefact")})
            if outcome.exit_tool == BACK_TO_PATCH:
                i = order.index("patch")
            elif outcome.exit_tool == FINISH_PATCH and state.no_change_reason is not None:
                i = order.index("report")  # V6: nothing to verify
            else:
                i += 1


def _brief(phase: Phase, allowed: list[str], state: PhasedRun, number: int) -> str:
    tools = ", ".join(allowed) if allowed else "none"
    exits = " or ".join(phase.exits)
    text = (f"Phase {number}: {phase.title}. Tools in this phase: {tools}. {phase.goal} "
            f"End this phase by calling {exits}.")
    if BACK_TO_PATCH in phase.exits:
        left = state.max_loopbacks - state.loopbacks
        text += f" Loop-backs to Patch left: {left}."
    return text


def reap(sandbox: Any) -> None:
    """Kill the sandbox's stray processes if it can (the Docker sandbox can; test
    fakes, which run nothing in the background, need not)."""
    fn = getattr(sandbox, "reap", None) if sandbox is not None else None
    if callable(fn):
        fn()


def code_changes(base: Path, workspace: Path) -> list[str]:
    """Files that differ from ``base`` (build/test artefacts and test files excluded)."""
    diff, skipped = workspace_tree_diff(base, workspace)
    paths = {p.path for p in parse_diff(diff)} if diff else set()
    for patch in parse_diff(diff) if diff else ():
        paths.update(x for x in (patch.old_path, patch.new_path) if x)
    paths.update(skipped_path(s) for s in skipped)
    return sorted(p for p in paths if not is_test_path(p))


def restore(base: Path, workspace: Path, rels: list[str]) -> list[str]:
    """Put ``rels`` back as they are in ``base`` (delete those ``base`` lacks)."""
    failed = []
    for rel in rels:
        try:
            # N1: lstat-checked, O_NOFOLLOW, parents walked without following links,
            # so a symlink the arm planted is replaced, never written through.
            safefs.copy_file(base, workspace, rel)
        except OSError:
            failed.append(rel)
    return failed


def _artefact(phase: str, artefact: dict[str, Any]) -> ToolOutput:
    return exit_output(f"{phase} artefact recorded; the phase is complete.",
                       {"phase": phase, "artefact": artefact},
                       **{"ares.phase": phase, "ares.artefact": json_attr(artefact)})


def _exit(name: str, description: str, args: type[BaseModel],
          fn: Callable[[Any], ToolOutput]) -> BlueTool:
    return BlueTool(name, "other", description, args, fn)
