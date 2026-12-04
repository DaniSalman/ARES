"""Shared plumbing for the ARES Blue arms (tasks 4.1-4.4).

Every arm is a :class:`~ares.eval.blue.protocol.BlueSystem` built from
:class:`ArmDeps` (what the evaluator, or ``BlueAgent``, provides: the LLM
backend, the sandbox, the comment policy, the ``retest`` runner). One run of an
arm:

1. snapshots the pristine workspace OUTSIDE the workspace (:func:`snapshot`);
2. builds one :class:`~ares.blue.tools.base.ToolContext` per agent conversation
   and the :class:`~ares.blue.loop.BlueLoop` from it, so the loop, the tools and
   the spans share ONE meter and ONE tracer (:func:`open_run`);
3. starts the conversation with the report plus a top-level file listing
   (:func:`first_message`);
4. ends with :func:`finish_result`: the diff comes from the workspace, the usage
   from the ROOT meter (the whole run), the trace is exported as a
   NormalizedTrace JSONL, and a run that ended without ``submit`` says why.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ares.blue.loop import (
    BlueLoop,
    BlueTool,
    BudgetMeter,
    LLMBackend,
    LoopOutcome,
    ToolOutput,
    ToolOutputHook,
)
from ares.blue.prompts import report_message, result_renderer
from ares.blue.tools import RetestRunner, ToolContext, result_from_outcome, toolkit
from ares.blue.tools.base import CommentPolicy, ToolCounters
from ares.blue.tools.fs import ListArgs, list_dir
from ares.blue.tools.submit import Submission
from ares.blue.tracing import RunTracer
from ares.eval.blue.protocol import (
    RemediationResult,
    RemediationTask,
    Usage,
    protected_paths_text,
)
from ares.eval.blue.sandbox import Sandbox
from ares.eval.blue.trace import NormalizedTrace, from_otel
from ares.eval.blue.workspace import SKIP_DIRS, copy_tree

LLMFactory = Callable[[], LLMBackend]
SandboxFactory = Callable[[Path], Sandbox]
RetestFactory = Callable[[RemediationTask], RetestRunner]
ExtraTools = Callable[[ToolContext], Iterable[BlueTool]]


@dataclass(frozen=True)
class ArmDeps:
    """What an arm is built from (identical for every arm in a comparison).

    ``llm_factory`` is called once per ``remediate``; ``sandbox_for`` starts a
    sandbox with a given directory mounted as the workspace (``None``: shell and
    tests refuse); ``retest_for`` builds the run's eval ``RetestTool`` (needed
    only when ``"retest"`` is in ``task.tools``); traces are written to
    ``trace_dir`` (default: a fresh temporary directory per run).
    ``ranker_sandbox_for`` (M2-fix V9): the sandbox factory for the sample arm's
    ranker, which the evaluator tags so the ranker's sandbox counts are recorded
    apart from the samples' (default: ``sandbox_for``).
    """

    llm_factory: LLMFactory
    sandbox_for: SandboxFactory | None = None
    ranker_sandbox_for: SandboxFactory | None = None
    comment_policy: CommentPolicy = "raw"
    retest_for: RetestFactory | None = None
    trace_dir: Path | None = None
    clock: Callable[[], float] | None = field(default=None, compare=False)


def snapshot(workspace: Path, scratch: Path) -> Path:
    """An untouched copy of ``workspace`` under ``scratch`` (``.git`` left out)."""
    return copy_tree(workspace, scratch / "pristine", skip=SKIP_DIRS)


@contextmanager
def scratch_dir(prefix: str) -> Iterator[Path]:
    """A temporary directory outside every workspace, removed afterwards."""
    path = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@dataclass
class RunParts:
    """One agent conversation's context, tools, loop, tracer and sandbox."""

    ctx: ToolContext
    tools: dict[str, BlueTool]
    loop: BlueLoop
    tracer: RunTracer
    sandbox: Sandbox | None

    def close(self) -> None:
        if self.sandbox is not None:
            self.sandbox.stop()


def open_run(
    task: RemediationTask,
    deps: ArmDeps,
    *,
    llm: LLMBackend,
    meter: BudgetMeter,
    pristine: Path,
    retest: RetestRunner | None = None,
    agent: str = "main",
    extra_tools: ExtraTools | None = None,
    on_tool_output: ToolOutputHook | None = None,
    tracer: RunTracer | None = None,
) -> RunParts:
    """The context, toolkit and loop for one conversation on ``task.workspace``.

    The toolkit and ``extra_tools`` (e.g. phase exits) are bound to the same
    context, so the loop refuses any tool on another meter or tracer. ``tracer``
    may be shared by several conversations (the sample arm's samples), each with
    its own ``agent`` label. Starting the sandbox is charged to ``meter`` (wall).
    """
    tracer = tracer if tracer is not None else RunTracer()
    start = meter.clock()
    sandbox = deps.sandbox_for(task.workspace) if deps.sandbox_for is not None else None
    meter.charge(Usage(wall_s=max(0.0, meter.clock() - start)))
    try:
        ctx = ToolContext(workspace=task.workspace, pristine=pristine, task=task, meter=meter,
                          tracer=tracer, sandbox=sandbox, comment_policy=deps.comment_policy)
        tools = toolkit(ctx, retest)
        for tool in extra_tools(ctx) if extra_tools is not None else ():
            if tool.name in tools:
                raise ValueError(f"extra tool {tool.name!r} shadows a toolkit tool")
            tools[tool.name] = replace(tool, context=ctx)
        loop = BlueLoop.for_context(llm, ctx, tools, agent,
                                    render_result=result_renderer(deps.comment_policy),
                                    on_tool_output=on_tool_output)
    except BaseException:
        if sandbox is not None:
            sandbox.stop()
        raise
    return RunParts(ctx, tools, loop, tracer, sandbox)


def retest_runner(task: RemediationTask, deps: ArmDeps) -> RetestRunner | None:
    """The run's retest runner when the task enables ``retest`` (else None)."""
    if "retest" not in task.tools:
        return None
    if deps.retest_for is None:
        raise ValueError("retest is enabled for this task but the arm has no retest_for")
    return deps.retest_for(task)


def converse(run: RunParts, deps: ArmDeps) -> LoopOutcome:
    """One ``ares-blue-single`` conversation: the whole toolkit, exit = ``submit``."""
    from ares.blue.loop import SUBMIT
    from ares.blue.prompts import system_prompt

    names = [n for n in run.tools if n != SUBMIT]
    return run.loop.run(system_prompt(run.ctx.task, deps.comment_policy, run.tools),
                        [{"role": "user", "content": first_message(run.ctx)}],
                        allowed_tools=names, exit_tools=(SUBMIT,))


def first_message(ctx: ToolContext) -> str:
    """The report (untrusted) plus the workspace's top-level listing (harness-made)."""
    listing = list_dir(ctx, ListArgs(dir=".", recursive=False))
    render = result_renderer(ctx.comment_policy)
    shown = render("list", listing) if render is not None else listing.text
    return (f"{report_message(ctx.task)}\n\n"
            f"{protected_paths_text(ctx.task.protected_paths)}\n\n"  # N12: as the baseline
            f"Top-level files of the workspace (listed by the harness):\n{shown}")


def tool_names(tools: Iterable[str]) -> list[str]:
    return sorted(set(tools))


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text)[:80] or "run"


def trace_file(deps: ArmDeps, task: RemediationTask, arm: str) -> Path:
    """Where this run's NormalizedTrace JSONL goes (one new file per run)."""
    base = deps.trace_dir if deps.trace_dir is not None else \
        Path(tempfile.mkdtemp(prefix="ares-blue-trace-"))
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{_safe(task.case_id)}-{_safe(arm)}-{uuid.uuid4().hex[:8]}.jsonl"


def export_trace(path: Path, tracers: Iterable[RunTracer], run_id: str,
                 arm: str, *, agents: Iterable[str] | None = None) -> NormalizedTrace:
    """Merge the tracers' spans (agent labels kept) into one trace and write it.

    ``agents`` keeps only the spans of those agent labels (e.g. the selected sample).
    """
    keep = set(agents) if agents is not None else None
    tracers = list(tracers)
    spans: list[dict[str, Any]] = [
        s for t in tracers for s in t.span_dicts()
        if keep is None or str(s["attributes"].get("ares.agent", "main")) in keep]
    trace = from_otel(spans, run_id=run_id, arm=arm)
    trace.write(path)
    for t in tracers:  # opted-in OTLP export: the run's spans are out before it returns
        t.flush()
    return trace


def stop_note(outcome: LoopOutcome) -> str:
    """Why a run ended without ``submit`` (empty when it submitted)."""
    if isinstance(outcome.exit_data, Submission):
        return ""
    reason = f": {outcome.reason}" if outcome.reason else ""
    return f"[ARES: the run ended without submit ({outcome.stopped_by}{reason})]"


def finish_result(
    ctx: ToolContext,
    outcome: LoopOutcome,
    *,
    usage: Usage,
    trace_path: Path,
    counters: ToolCounters | None = None,
    notes: Iterable[str] = (),
) -> RemediationResult:
    """The arm's result: workspace diff, root usage, trace, and why it stopped.

    ``budget_exhausted`` comes from how the loop stopped; ``error`` and
    ``no_tool`` keep the current diff with no verdict.
    """
    result = result_from_outcome(ctx, outcome, usage=usage, trace_path=trace_path,
                                 counters=counters if counters is not None else ctx.counters)
    result = result.model_copy(update={"stopped_by": outcome.stopped_by,
                                       "stop_reason": outcome.reason,
                                       "error_kind": outcome.error_kind})
    extra = tuple(n for n in (stop_note(outcome), *notes) if n)
    # harness notes never go into final_report (the judges read it as the agent's words)
    return result.model_copy(update={"harness_notes": extra}) if extra else result


def artefact_note(title: str, artefacts: Any) -> str:
    """A JSON block for ``harness_notes`` (phase artefacts, sweep triage, ranking)."""
    return f"[ARES {title}]\n{json.dumps(artefacts, indent=1, sort_keys=True, default=str)}"


def json_attr(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def exit_output(text: str, data: Any, **attributes: str | int | float | bool) -> ToolOutput:
    return ToolOutput(text=text, data=data, attributes=attributes)
