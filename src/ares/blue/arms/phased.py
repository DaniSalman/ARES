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
                                                     the workspace diff is empty)
Verify        read, search, shell, run_tests,        ``finish_verify(verify_log)`` or
              [retest]                               ``back_to_patch(reason)``, at
                                                     most ``max_loopbacks`` (<= 2)
                                                     times
Report        (none)                                 ``submit``
============  =====================================  ===============================

Verify does not offer ``edit``/``write``: changing the code means going back to
Patch, which is what the loop-back limit bounds. ``code_graph`` is not built, so
it is never offered (the toolkit refuses a task that enables it).

Every exit artefact is recorded on its tool span (``ares.phase``,
``ares.artefact``) and listed in ``harness_notes``. A phase that stops on the
budget, a model error or replies without tool calls ends the run with the
current workspace diff (``budget_exhausted`` set by the budget only).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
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
from ares.eval.blue.protocol import RemediationResult, RemediationTask

NAME = "ares-blue-phased"
MAX_LOOPBACKS = 2

FINISH_LOCALIZE = "finish_localize"
FINISH_ROOT_CAUSE = "finish_root_cause"
FINISH_PATCH = "finish_patch"
FINISH_VERIFY = "finish_verify"
BACK_TO_PATCH = "back_to_patch"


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
    pass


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
          "Make the smallest correct change that restores the invariant."),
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
            _exit(FINISH_PATCH, "End Patch (refused while the workspace diff is empty).",
                  FinishPatchArgs, lambda _a: self._patch(ctx, state)),
            _exit(FINISH_VERIFY, "End Verify with what you ran and what it showed.",
                  FinishVerifyArgs, lambda a: _artefact("verify", a.model_dump())),
            _exit(BACK_TO_PATCH, "Go back to Patch (limited number of times).",
                  BackToPatchArgs, lambda a: self._back(state, a)),
        ]

    def patch_problems(self, ctx: ToolContext, state: PhasedRun) -> list[str]:
        """Why Patch may not end yet (empty: it may)."""
        diff, skipped = workspace_diff(ctx)
        if not diff:
            more = f" (only binary changes: {', '.join(skipped)})" if skipped else ""
            return [f"the workspace diff is empty{more}; change the code first"]
        return []

    def on_tool_output(self, state: PhasedRun) -> ToolOutputHook | None:
        """The loop's tool-output hook for this run (None: phased needs none)."""
        return None

    def report_notes(self, state: PhasedRun) -> list[str]:
        return [artefact_note("phase artefacts", state.artefacts)] if state.artefacts else []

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

    def _patch(self, ctx: ToolContext, state: PhasedRun) -> ToolOutput:
        problems = self.patch_problems(ctx, state)
        if problems:
            raise ToolError("refused: Patch cannot end yet: " + "; ".join(problems))
        diff, _ = workspace_diff(ctx)
        return _artefact("patch", {"diff_lines": diff.count("\n")})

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
            meter = BudgetMeter(task.budget, clock=deps.clock)
            run = open_run(task, deps, llm=deps.llm_factory(), meter=meter, pristine=pristine,
                           retest=retest_runner(task, deps),
                           extra_tools=lambda ctx: self.phase_tools(ctx, state),
                           on_tool_output=self.on_tool_output(state))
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


def _artefact(phase: str, artefact: dict[str, Any]) -> ToolOutput:
    return exit_output(f"{phase} artefact recorded; the phase is complete.",
                       {"phase": phase, "artefact": artefact},
                       **{"ares.phase": phase, "ares.artefact": json_attr(artefact)})


def _exit(name: str, description: str, args: type[BaseModel],
          fn: Callable[[Any], ToolOutput]) -> BlueTool:
    return BlueTool(name, "other", description, args, fn)
