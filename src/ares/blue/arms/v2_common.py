"""What the two v2 arms share (design §3, §7; tasks 4.1, 5.1).

**Held-diff delivery at a limit stop.** The v2 arms show the model NO budget information (no
remaining-calls or tokens line, no reserve, no statement of a limit), reserve nothing, enter no
closing mode and submit nothing on the model's behalf. When the wall-clock limit or a safety
ceiling is reached before the model submits, the loop ends on its own budget check and the arm
delivers the workspace diff as it stands: ``harness_notes`` gets one ``limit_stop: <kind>``
line, ``final_report`` stays empty and ``finding_verdict`` stays ``None``, exactly as for the
frozen arms (:func:`v2_finish`). This uses no model call, no tool call and no budget: it reads
the workspace through the frozen result builder. It never selects, reverts or repairs the diff
and never touches ``retest``, an oracle or case information.

**Building a run.** :func:`open_v2_run` is the v2 counterpart of the frozen ``open_run``: the
frozen toolkit as built for every arm, ``shell``/``run_tests``/``edit``/``write`` WRAPPED (never
reimplemented) when the guard is on, ``read_many`` and ``graph_query`` added, and the semantic
graph built from the workspace before the first model call. Round 3: the context compaction is
off by default (``compaction``), and every tool is wrapped by the no-progress nudge
(``no_progress_nudge``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ares.blue.arms.base import ExtraTools, RunParts, finish_result, first_message
from ares.blue.config import V2Config, V21Config, V22Config
from ares.blue.context_v2 import CompactingLLM, CompactionPolicy
from ares.blue.loop import SUBMIT, BlueLoop, BudgetMeter, LoopOutcome, ToolOutputHook
from ares.blue.prompts import result_renderer
from ares.blue.tools import RetestRunner, toolkit
from ares.blue.tools.base import ToolContext, ToolCounters
from ares.blue.tools.code_graph.build import CodeGraph
from ares.blue.tools.edit_v2 import noop_guard_edit_tools
from ares.blue.tools.finish_v2 import v2_submit_tool
from ares.blue.tools.graph_first import graph_first_tools
from ares.blue.tools.graph_query import graph_query_tool
from ares.blue.tools.guard import Guard, guard_exec_tools
from ares.blue.tools.progress_nudge import NOTE, NOTE_ROOT_CAUSE, progress_nudge_tools
from ares.blue.tools.read_many import read_many_tool
from ares.blue.tools.repo_map import build_repo_map, build_route_table
from ares.blue.tools.submit import Submission
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.blue.tracing import RunTracer
from ares.eval.blue.protocol import Budget, RemediationResult, RemediationTask, Usage
from ares.eval.blue.v2_limits import derive_limit_kind

LIMIT_NOTE = "limit_stop: {kind}"


def limit_stop_kind(outcome: LoopOutcome, usage: Usage, budget: Budget) -> str | None:
    """The kind of limit that ended a run that did not submit (None: it submitted, or it
    ended some other way: an error, replies without a tool call)."""
    return derive_limit_kind(
        usage, budget, submitted=isinstance(outcome.exit_data, Submission),
        flagged=outcome.stopped_by == "budget")


def v2_finish(ctx: ToolContext, outcome: LoopOutcome, *, usage: Usage, trace_path: Path,
              budget: Budget, diag: V2Diagnostics, counters: ToolCounters | None = None,
              notes: Iterable[str] = ()) -> RemediationResult:
    """The v2 arm's result: the workspace diff as it stands, the usual stop note, the
    ``limit_stop`` line when a limit ended the run, and the v2 diagnostics note.

    A run that ended on ``submit`` carries the submission; any other end carries the held
    diff, an empty ``final_report`` and no verdict (``finish_result`` does this for every
    arm).
    """
    kind = limit_stop_kind(outcome, usage, budget) if outcome.stopped_by == "budget" else None
    diag.set_limit_stop(kind)
    extra = [*notes, diag.note()]
    if kind is not None:
        extra.insert(0, LIMIT_NOTE.format(kind=kind))
    return finish_result(ctx, outcome, usage=usage, trace_path=trace_path, counters=counters,
                         notes=extra)


@dataclass
class V2Run:
    """One v2 conversation: the run parts plus the v2 pieces the arm reports on."""

    parts: RunParts
    diag: V2Diagnostics
    config: V2Config
    graph: CodeGraph | None
    guard: Guard | None

    def first_message(self, task: RemediationTask) -> str:
        """The first user message: the report and the listing (as every arm), and the repo
        map when that switch is on and the report names something the graph knows."""
        text = first_message(self.parts.ctx)
        if self.config.repo_map and self.graph is not None:
            self.diag.repo_map = True
            mapped = (build_repo_map(task.report, self.graph.graph)
                      or build_route_table(self.graph.graph))  # a table if the report names nothing
            if mapped:
                text += f"\n\n{mapped}"
        return text

    def finish_graph_note(self) -> None:
        """Refresh the diagnostics' graph block at the end of the run (the final digest next
        to the digest of the graph the run started with)."""
        if self.graph is not None and not self.graph.graph.status.startswith("unavailable"):
            self.graph.refresh()  # the model's last edits
            summary = dict(self.graph.summary())
            summary["graph_digest_start"] = self.diag.graph.get("graph_digest", "")
            self.diag.set_graph(summary)


def open_v2_run(
    task: RemediationTask,
    deps: Any,
    config: V2Config,
    *,
    llm: Any,
    meter: BudgetMeter,
    pristine: Path,
    diag: V2Diagnostics,
    retest: RetestRunner | None = None,
    extra_tools: ExtraTools | None = None,
    on_tool_output: ToolOutputHook | None = None,
    agent: str = "main",
) -> V2Run:
    """The v2 counterpart of :func:`ares.blue.arms.base.open_run`.

    The frozen toolkit is built as for every arm, then ``shell``/``run_tests`` and
    ``edit``/``write`` are wrapped when ``config.guard`` is on, and ``read_many`` and (when
    ``config.graph`` is on and the build did not fail) ``graph_query`` are added;
    ``extra_tools`` (the sweep arm's phase exits) are added last and may not shadow a tool. The
    graph is built here, before the first model call, from the workspace through the tool layer;
    its wall time is charged to ``meter`` (not a tool call). Starting the sandbox is charged
    too, as for every arm.
    """
    tracer = RunTracer()
    start = meter.clock()
    sandbox = deps.sandbox_for(task.workspace) if deps.sandbox_for is not None else None
    meter.charge(Usage(wall_s=max(0.0, meter.clock() - start)))
    try:
        ctx = ToolContext(workspace=task.workspace, pristine=pristine, task=task, meter=meter,
                          tracer=tracer, sandbox=sandbox, comment_policy=deps.comment_policy)
        tools = toolkit(ctx, retest)
        guard: Guard | None = None
        if config.guard:
            guard = Guard(ctx, diag, family_threshold=config.family_threshold)
            tools = noop_guard_edit_tools(ctx, guard_exec_tools(ctx, tools, guard), guard)
        if config.finish_step and SUBMIT in tools:
            tools[SUBMIT] = replace(v2_submit_tool(ctx, tools[SUBMIT], diag=diag), context=ctx)
        tools["read_many"] = replace(
            read_many_tool(ctx, max_items=config.read_many_max_items, diag=diag), context=ctx)
        graph: CodeGraph | None = None
        if config.graph:
            graph = CodeGraph(ctx, extractor=config.graph_extractor,
                              dispatch=isinstance(config, V21Config) and config.dispatch_routes)
            graph.build()
            meter.charge(Usage(wall_s=graph.build_s))  # charged to the run meter, as other_s
            diag.set_graph(graph.summary())
            if not graph.graph.status.startswith("unavailable"):
                tools["graph_query"] = replace(
                    graph_query_tool(ctx, graph, diag, v21=isinstance(config, V21Config)),
                    context=ctx)
        if config.graph_first and graph is not None and graph.graph.nodes:
            # (a graph with no node, e.g. a language no extractor reads, has nothing to query:
            # the gate then stays open instead of forcing a query that can only say "no rows")
            tools = graph_first_tools(
                tools, diag,
                lexical_search=isinstance(config, V22Config) and config.graph_first_lexical)
        for tool in extra_tools(ctx) if extra_tools is not None else ():
            if tool.name in tools:
                raise ValueError(f"extra tool {tool.name!r} shadows a toolkit tool")
            tools[tool.name] = replace(tool, context=ctx)
        note = NOTE_ROOT_CAUSE if isinstance(config, V22Config) \
            and config.nudge_style == "root_cause" else NOTE
        tools = progress_nudge_tools(tools, diag, after=config.no_progress_nudge, guard=guard,
                                     note=note)
        if config.compaction:
            llm = CompactingLLM(llm, CompactionPolicy(keep_full=config.compaction_keep_full), diag)
        loop = BlueLoop.for_context(llm, ctx, tools, agent,
                                    render_result=result_renderer(deps.comment_policy),
                                    on_tool_output=on_tool_output)
    except BaseException:
        if sandbox is not None:
            sandbox.stop()
        raise
    return V2Run(RunParts(ctx, tools, loop, tracer, sandbox), diag, config, graph, guard)
