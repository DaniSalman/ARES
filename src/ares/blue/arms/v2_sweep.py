"""``ares-blue-v2-sweep``: the slim sweep (design §6; tasks 5.2 to 5.4).

Frozen sweep ceremony: Localize, Root-cause, Sweep, Patch, Verify, Report with seven exit calls
before any real work and 25 rejected exits across the 11 stopped sweep runs. Under a time limit
that ceremony is wall time and tokens, so v2 cuts it:

=============================  ====================================================================
Phase                          Tools and exit
=============================  ====================================================================
Analyze                        read, read_many, search, list, graph_query; ONE exit
                               ``finish_analysis(sink_hypotheses, invariant, pattern)``
Sweep                          read, read_many, search, sweep_query (capped), graph_query
                               (``siblings`` and ``unguarded_routes`` are the structural way to
                               find same-shape sinks); exit ``finish_sweep``, which is TOLERANT
Patch                          read, read_many, search, graph_query, edit, write; exit
                               ``finish_patch`` with a VERIFIED ``resolved_elsewhere``
Verify and Report              shell, run_tests, [retest], read, read_many, search; exit
                               ``submit`` (the verify log is in ``final_report``) or, at most
                               once, ``back_to_patch``
=============================  ====================================================================

Ceremony is ``finish_analysis``, ``finish_sweep``, ``finish_patch``, ``submit``: four calls.
There is no closing mode and no gate override: a limit stop delivers the workspace diff as it
stands whatever phase the run is in (:func:`ares.blue.arms.v2_common.v2_finish`). Every phase-exit
refusal names ALL of its missing or invalid items in one message, so a second attempt succeeds.

The phase machinery (:class:`~ares.blue.arms.phased.PhasedArm`: one conversation, shared message
history, the Verify code guard, the no-change rule) is the frozen arm's, composed not edited.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.arms.base import (
    ArmDeps,
    artefact_note,
    exit_output,
    export_trace,
    json_attr,
    retest_runner,
    scratch_dir,
    snapshot,
    trace_file,
)
from ares.blue.arms.phased import (
    BACK_TO_PATCH,
    FINISH_PATCH,
    BackToPatchArgs,
    FinishPatchArgs,
    Phase,
    PhasedArm,
    PhasedRun,
    SinkHypothesis,
    _artefact,
    _exit,
)
from ares.blue.arms.sweep import (
    Resolution,
    SweepQueryArgs,
    TriageEntry,
    _changed,
    _file_line,
    _listed,
)
from ares.blue.arms.v2_codediff import changed_line_kind
from ares.blue.arms.v2_common import open_v2_run, v2_finish
from ares.blue.config import V2Config
from ares.blue.loop import (
    SUBMIT,
    BlueTool,
    BudgetMeter,
    LoopOutcome,
    ToolError,
    ToolOutput,
    ToolOutputHook,
)
from ares.blue.prompts import ROLE_V2, system_prompt_v2
from ares.blue.tools.base import ToolContext
from ares.blue.tools.code_graph import queries
from ares.blue.tools.code_graph.build import LANG_OF_EXT, CodeGraph
from ares.blue.tools.code_graph.model import Graph, Node
from ares.blue.tools.fs import SearchArgs, StrippedFirstSearchArgs, search_files
from ares.blue.tools.submit import workspace_diff
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.diffs import FilePatch, parse_diff
from ares.eval.blue.protocol import RemediationResult, RemediationTask
from ares.eval.blue.workspace import SKIP_DIRS, copy_tree

NAME = "ares-blue-v2-sweep"
FINISH_ANALYSIS = "finish_analysis"
FINISH_SWEEP = "finish_sweep"
SWEEP_QUERY = "sweep_query"
PATCH_WINDOW = 5  # a same-bug hit is patched by a changed line within +-5 lines of it
MAX_BACKS = 1
RELATE_DEPTH = 3  # a `by` reached from the hit's handler along calls/routes_to in <= 3 steps

V2_SWEEP_SUBMIT = (
    "Each phase before the last ends only through its own exit tool. To finish the run, in the "
    "final Verify and Report phase, do not write that JSON object as a plain reply: call the "
    "submit tool with it as submit's arguments, putting what you ran and what it showed in "
    "final_report. Scratch files belong in a scratch directory outside the "
    "repository (for example /tmp/verify/), never in the diff: a new test file in the "
    "repository is removed before the diff is delivered and submit is refused until none is "
    "left, so leave emitted_tests empty. Submit is offered only in that phase, and it is the "
    "only way to end the run."
)
WORKFLOW = (
    "This run is split into four phases: Analyze, Sweep, Patch, Verify and Report. Each phase "
    "offers only some tools and ends only when you call its exit tool with the required "
    "artefact; the user message at the start of each phase names its tools and its exit. Edits "
    "are possible only in the Patch phase; from Verify and Report you may go back to Patch "
    "once. graph_query shows the structure of the application (routes, handlers, services, "
    "repositories, guards): its rows are leads to read, never findings. Read the code of a "
    "candidate before you triage it."
)


class FinishAnalysisArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sink_hypotheses: list[SinkHypothesis] = Field(
        min_length=1, description="At least one hypothesis of where the vulnerability is.")
    invariant: str = Field(min_length=1, description="What must hold for the code to be safe.")
    pattern: str = Field(min_length=1, description="How a violation looks in the code.")


class FinishSweepArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    triage: list[TriageEntry] = Field(
        default_factory=list,
        description="One entry for each candidate you judged: a sweep_query hit, or a route or "
                    "node a graph_query result showed. Hits you leave out are recorded as "
                    "unsure.")


class SweepFinishPatchArgs(FinishPatchArgs):
    resolved_elsewhere: list[Resolution] = Field(
        default_factory=list,
        description="Same-bug hits fixed by a change that is not near them: the hit, a "
                    "changed line (file:line) and why. The changed line must lie in a changed "
                    "hunk AND be related to the hit in the code graph (the same function, a "
                    "function the hit's handler calls, a guard on the hit's route, or shared "
                    "data access).")


@dataclass
class V2SweepState:
    queries: list[dict[str, Any]] = field(default_factory=list)  # sweep_query calls that ran
    graph_queries: int = 0
    hits: set[tuple[str, int]] = field(default_factory=set)  # sweep_query rows shown
    shown: set[tuple[str, int]] = field(default_factory=set)  # graph_query rows shown
    triage: list[dict[str, Any]] = field(default_factory=list)
    resolutions: list[dict[str, Any]] = field(default_factory=list)
    graph: CodeGraph | None = None
    diag: V2Diagnostics = field(default_factory=V2Diagnostics)
    # v2.1 (unused by the round-3 arm): the inventory the model listed in Analyze (accepted as
    # triage targets), and the other-defect hits it recorded as not fixed, with the reason
    inventory: list[dict[str, Any]] = field(default_factory=list)
    not_fixed: list[dict[str, Any]] = field(default_factory=list)


def _sweep(state: PhasedRun) -> V2SweepState:
    sweep = state.extra.setdefault("v2sweep", V2SweepState())
    if not isinstance(sweep, V2SweepState):
        raise TypeError("phase state 'v2sweep' is not a V2SweepState")
    return sweep


V2_PHASES: dict[str, Phase] = {p.name: p for p in (
    Phase("analyze", "Analyze", ("read", "read_many", "search", "list", "graph_query"),
          (FINISH_ANALYSIS,),
          "First run one graph_query on the reported route or sink (kind=find, then its guards "
          "or siblings) before you read any file; its rows are leads to read, never findings. "
          "Find where the reported vulnerability is. The report is a hypothesis: check the "
          "place it names, each claim about scope and the fix it suggests against the code. "
          "Then state the invariant the code must keep and the code pattern that breaks it. "
          "Do not change any file yet."),
    Phase("sweep", "Sweep",
          ("read", "read_many", "search", SWEEP_QUERY, "graph_query"), (FINISH_SWEEP,),
          "Look for the same flaw elsewhere: turn the pattern into sweep_query calls and use "
          "graph_query (siblings of the reported route, unguarded_routes for the sink). Read "
          "the code of each candidate, then triage the ones you judged as same-bug, safe or "
          "unsure, with evidence. Every same-bug hit must be patched."),
    Phase("patch", "Patch",
          ("read", "read_many", "search", "graph_query", "edit", "write"), (FINISH_PATCH,),
          "Fix the root cause everywhere it occurs, without changing behaviour a legitimate "
          "caller relies on. Fix the vulnerability class at the sink (parameterize the query, "
          "authorize by owner, canonicalize the path and check it against the allowed root), "
          "not the reported payload: a check that matches only the report's example leaves a "
          "variant open. If no change is right, call finish_patch with no_change_reason "
          "instead."),
    Phase("verify", "Verify and Report",
          ("read", "read_many", "search", "shell", "run_tests", "retest"),
          (SUBMIT, BACK_TO_PATCH),
          "Check the patch with the repository's own tests and build: run the tests (and "
          "retest, if offered) and read your diff again. Do not write or run attack, exploit, "
          "variant or proof-of-concept scripts or requests, not even against the workspace's "
          "own sandbox; if you doubt that the fix covers every site, look for any other site "
          "that is still open by reading and search. If a site is still open, or the fix only "
          "stops the reported input, go back to Patch with the reason (once). When it is verified, "
          "submit your structured report, with what you ran and what it showed in "
          "final_report."),
)}


class V2SweepArm(PhasedArm):
    """``ares-blue-v2-sweep`` (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    phase_order = ("analyze", "sweep", "patch", "verify")
    # what the v2.1 subclass changes (the round-3 values are the defaults)
    config_cls: type[V2Config] = V2Config
    workflow = WORKFLOW
    submit_text = V2_SWEEP_SUBMIT
    role = ROLE_V2
    analysis_args: type[BaseModel] = FinishAnalysisArgs
    sweep_args: type[BaseModel] = FinishSweepArgs
    patch_args: type[BaseModel] = SweepFinishPatchArgs
    analysis_text = "End Analyze with your sink hypotheses, the invariant and the pattern."
    patch_verdicts: tuple[str, ...] = ("same-bug",)  # triage verdicts Patch must resolve
    patch_label = "same-bug"  # how the refusals name them
    verdicts: tuple[str, ...] = ("same-bug", "safe", "unsure")  # the counts in the artefact

    def __init__(self, deps: ArmDeps, config: V2Config | None = None) -> None:
        super().__init__(deps, max_loopbacks=MAX_BACKS)
        self.config = config or self.config_cls.model_validate({"arm": self.name})
        if self.config.arm != self.name:
            raise ValueError(f"{self.name}: given the configuration of {self.config.arm!r}")

    def phases(self) -> dict[str, Phase]:
        return V2_PHASES

    def new_diag(self) -> V2Diagnostics:
        return V2Diagnostics(sweep=True)

    # -- tools -------------------------------------------------------------------------

    def phase_tools(self, ctx: ToolContext, state: PhasedRun) -> list[BlueTool]:
        sweep = _sweep(state)
        cap = self.config.sweep_query_cap
        args_cls = StrippedFirstSearchArgs if ctx.comment_policy == "stripped-first" \
            else SearchArgs

        def run_query(a: SweepQueryArgs) -> ToolOutput:
            done = len(sweep.queries)
            if done >= cap:
                raise ToolError(f"refused: {done} of {cap} sweep queries used; triage the hits "
                                "you have and use graph_query (siblings, unguarded_routes) for "
                                "more candidates")
            out = search_files(ctx, args_cls.model_validate(
                {"pattern": a.regex, "glob": a.glob}), complete=True)  # policy's default view
            sweep.diag.sweep_queries += 1
            return out

        query = BlueTool(SWEEP_QUERY, "search",
                         "Run one sweep query (regex search); its hits are candidates to "
                         "triage.", SweepQueryArgs, run_query)
        analysis = _exit(FINISH_ANALYSIS, self.analysis_text, self.analysis_args,
                         self._counted(sweep, lambda a: self._analysis(ctx, a, sweep)))
        finish = _exit(FINISH_SWEEP, "End Sweep with the triage of the candidates you judged "
                       "(hits you leave out are recorded as unsure).", self.sweep_args,
                       self._counted(sweep, lambda a: self._finish_sweep(ctx, state, a)))
        patch = _exit(FINISH_PATCH, "End Patch (refused while the workspace diff is empty, "
                      f"unless you give no_change_reason, or while a {self.patch_label} hit is "
                      "unpatched and not verifiably resolved elsewhere).", self.patch_args,
                      self._counted(sweep, lambda a: self._patch(ctx, state, a)))
        back = _exit(BACK_TO_PATCH, "Go back to Patch (once).", BackToPatchArgs,
                     self._counted(sweep, lambda a: self._back(state, a)))
        return [query, analysis, finish, patch, back]

    @staticmethod
    def _counted(sweep: V2SweepState, fn: Any) -> Any:
        """A phase exit that counts its refusals in the diagnostics."""
        def run(args: Any) -> ToolOutput:
            try:
                return fn(args)  # type: ignore[no-any-return]
            except ToolError:
                sweep.diag.phase_exit_rejections += 1
                raise

        return run

    def on_tool_output(self, state: PhasedRun) -> ToolOutputHook | None:
        sweep = _sweep(state)
        base = super().on_tool_output(state)

        def record(name: str, out: ToolOutput) -> ToolOutput | None:
            if name == SWEEP_QUERY:
                rows = [(str(h["path"]), int(h["line"])) for h in (out.data or ())]
                a = out.attributes
                sweep.queries.append({
                    "hits": len(rows), "capped": bool(a.get("ares.search_capped")),
                    "truncated": bool(a.get("ares.search_truncated")),
                    "partial": bool(a.get("ares.search_partial"))})
                sweep.hits.update(rows)  # only the hits the model was shown
            elif name == "graph_query":
                sweep.graph_queries += 1
                sweep.shown.update((str(d["path"]), int(d["line"])) for d in (out.data or ()))
            try:
                return base(name, out) if base is not None else None
            except ToolError:
                if name == SUBMIT:
                    sweep.diag.phase_exit_rejections += 1
                raise

        return record

    # -- the exits ---------------------------------------------------------------------

    def _analysis(self, ctx: ToolContext, args: Any, sweep: V2SweepState | None = None
                  ) -> ToolOutput:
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
            raise ToolError("refused: every sink hypothesis must name a workspace file; not "
                            "found: " + "; ".join(missing))
        return _artefact("analyze", {"sink_hypotheses": sinks, "invariant": args.invariant,
                                     "pattern": args.pattern})

    def _triage_problems(self, sweep: V2SweepState,
                         entries: dict[tuple[str, int], dict[str, Any]]) -> list[str]:
        """Extra reasons to refuse a triage (none in the round-3 arm)."""
        return []

    def _auto_candidates(self, sweep: V2SweepState) -> set[tuple[str, int]]:
        """The shown candidates a triage that leaves them out records as ``unsure``."""
        return set(sweep.hits)

    def _finish_sweep(self, ctx: ToolContext, state: PhasedRun, args: Any) -> ToolOutput:
        sweep = _sweep(state)
        ran = len(sweep.queries) + sweep.graph_queries
        if not ran:
            raise ToolError(f"refused: run at least one {SWEEP_QUERY} or graph_query before "
                            f"{FINISH_SWEEP}")
        entries: dict[tuple[str, int], dict[str, Any]] = {}
        dup: list[tuple[str, int]] = []
        for e in args.triage:
            try:
                _target, rel = ctx.resolve(e.file)
            except ToolError:
                rel = e.file  # reported below as never shown
            if (rel, e.line) in entries:
                dup.append((rel, e.line))
            entries[(rel, e.line)] = {**e.model_dump(), "file": rel}
        problems: list[str] = []
        unknown = sorted(set(entries) - sweep.hits - sweep.shown)
        if unknown:
            problems.append(f"{len(unknown)} triage entr(y/ies) were never shown by a "
                            f"{SWEEP_QUERY} or graph_query result: {_listed(unknown)}; triage "
                            "only candidates you were shown")
        if dup:
            problems.append(f"hit(s) triaged more than once: {_listed(sorted(set(dup)))}; give "
                            "each one verdict")
        problems += self._triage_problems(sweep, entries)
        if problems:
            raise ToolError("refused: " + "; ".join(problems))
        auto = sorted(self._auto_candidates(sweep) - set(entries))
        triage = [entries[k] for k in sorted(entries)]
        for f, n in auto:
            triage.append({"file": f, "line": n, "verdict": "unsure", "auto": True,
                           "evidence": "not triaged by the model"})
        sweep.triage = sorted(triage, key=lambda t: (t["file"], t["line"]))
        sweep.diag.auto_triaged += len(auto)
        counts = {v: sum(1 for t in sweep.triage if t["verdict"] == v) for v in self.verdicts}
        artefact = {"queries": len(sweep.queries), "graph_queries": sweep.graph_queries,
                    "hits": len(sweep.hits), **counts, "auto_triaged": len(auto),
                    "capped": any(q["capped"] for q in sweep.queries),
                    "truncated": any(q["truncated"] for q in sweep.queries),
                    "partial": any(q["partial"] for q in sweep.queries)}
        tail = f" {len(auto)} omitted hit(s) were auto-triaged as unsure." if auto else ""
        return exit_output(
            f"sweep triage recorded ({sum(counts[v] for v in self.patch_verdicts)} "
            f"{self.patch_label} hit(s) to patch).{tail} The phase is complete.",
            {"phase": "sweep", "artefact": artefact},
            **{"ares.phase": "sweep", "ares.artefact": json_attr(artefact),
               "ares.triage": json_attr(sweep.triage)})

    def patch_problems(self, ctx: ToolContext, state: PhasedRun,
                       args: FinishPatchArgs | None = None) -> list[str]:
        """EVERY reason Patch may not end yet, in one list (so one message names them all)."""
        sweep = _sweep(state)
        sweep.resolutions = []
        problems = super().patch_problems(ctx, state, args)
        same = sorted((t["file"], t["line"]) for t in sweep.triage
                      if t["verdict"] in self.patch_verdicts)
        if not same:
            return problems
        diff, _ = workspace_diff(ctx)
        patches = parse_diff(diff) if diff else []
        unpatched = [(f, n) for f, n in same
                     if not any(f in (p.old_path, p.new_path) and (p.is_deleted or any(
                         h.touches(n - PATCH_WINDOW, n + PATCH_WINDOW) for h in p.hunks))
                         for p in patches)]
        given = args.resolved_elsewhere if isinstance(args, SweepFinishPatchArgs) else []
        resolved: dict[tuple[str, int], dict[str, Any]] = {}
        bad: list[str] = []
        for r in given:
            hit, by = _file_line(ctx, r.hit), _file_line(ctx, r.by)
            if hit is None:
                bad.append(f"resolved_elsewhere.hit {r.hit!r} is not a file:line")
                continue
            if by is None:
                bad.append(f"resolved_elsewhere.by {r.by!r} is not a file:line")
                continue
            if hit not in unpatched:
                bad.append(f"{r.hit} is not an unpatched same-bug hit")
                continue
            reason = self.verify_resolution(ctx, state, hit, by, patches, diff)
            if isinstance(reason, str) and reason.startswith("refused:"):
                sweep.diag.resolved_refused += 1
                bad.append(f"{r.hit} resolved by {r.by}: {reason[len('refused: '):]}")
            else:
                resolved[hit] = {"hit": f"{hit[0]}:{hit[1]}", "by": f"{by[0]}:{by[1]}",
                                 "justification": r.justification, "relation": reason}
        if bad:
            problems.append("resolved_elsewhere: " + "; ".join(bad))
        waived, waiver_problems = self._waivers(ctx, sweep, args, [
            k for k in unpatched if k not in resolved])
        problems += waiver_problems
        left = [k for k in unpatched if k not in resolved and k not in waived]
        if left:
            problems.append(
                f"{len(left)} {self.patch_label} hit(s) have no changed line within "
                f"{PATCH_WINDOW} lines "
                f"and no verified resolved_elsewhere: {_listed(left)} (patch the hit, or list "
                "it in resolved_elsewhere with a changed line the graph relates to it, or "
                "triage it unsure/safe with evidence)")
        if not problems:
            sweep.resolutions = [resolved[k] for k in sorted(resolved)]
            sweep.diag.resolved_accepted += len(resolved)
        return problems

    def _waivers(self, ctx: ToolContext, sweep: V2SweepState, args: FinishPatchArgs | None,
                 unpatched: list[tuple[str, int]]) -> tuple[set[tuple[str, int]], list[str]]:
        """Hits Patch may leave unpatched on the model's own account, and why a request to was
        refused. None in the round-3 arm: every same-bug hit is patched or resolved."""
        return set(), []

    def patch_artefact(self, state: PhasedRun, args: FinishPatchArgs) -> dict[str, Any]:
        res = _sweep(state).resolutions
        return {"resolved_elsewhere": res} if res else {}

    def _back(self, state: PhasedRun, args: BackToPatchArgs) -> ToolOutput:
        if state.loopbacks >= state.max_loopbacks:
            raise ToolError(f"refused: you can go back to Patch only {state.max_loopbacks} "
                            "time and it is used; verify what you have and call submit")
        state.loopbacks += 1
        return _artefact("back_to_patch", {**args.model_dump(), "loopback": state.loopbacks})

    # -- verified resolved_elsewhere (task 5.3) ----------------------------------------

    def verify_resolution(self, ctx: ToolContext, state: PhasedRun, hit: tuple[str, int],
                          by: tuple[str, int], patches: list[FilePatch],
                          diff: str | None = None) -> str:
        """The graph relation that makes ``by`` a fix for ``hit`` (a short label), or
        ``refused: <which condition failed>`` (see :func:`verify_relation`)."""
        sweep = _sweep(state)
        return verify_relation(ctx, sweep.graph, hit, by, patches, diff)

    # -- the run -----------------------------------------------------------------------

    def report_notes(self, state: PhasedRun) -> list[str]:
        notes = super().report_notes(state)
        sweep = _sweep(state)
        if sweep.resolutions:
            notes.append(artefact_note("sweep resolved elsewhere", sweep.resolutions))
        if sweep.triage:
            notes.append(artefact_note("sweep triage", sweep.triage))
        return notes

    def remediate(self, task: RemediationTask) -> RemediationResult:
        deps = self.deps
        state = PhasedRun(max_loopbacks=self.max_loopbacks)
        sweep = _sweep(state)
        diag = sweep.diag = self.new_diag()
        phases = self.phases()
        with scratch_dir(f"{self.name}-") as scratch:
            pristine = snapshot(task.workspace, scratch)
            state.workspace, state.scratch = task.workspace, scratch
            meter = BudgetMeter(task.budget, clock=deps.clock)
            run = open_v2_run(
                task, deps, self.config, llm=deps.llm_factory(), meter=meter,
                pristine=pristine, diag=diag, retest=retest_runner(task, deps),
                extra_tools=lambda ctx: self.phase_tools(ctx, state),
                on_tool_output=self.on_tool_output(state))
            parts = run.parts
            state.sandbox = parts.ctx.sandbox
            sweep.graph = run.graph
            try:
                visible = [n for p in self.phase_order for n in (*phases[p].tools,
                                                                 *phases[p].exits)
                           if n in parts.tools]
                system = system_prompt_v2(task, deps.comment_policy, visible, self.workflow,
                                          self.submit_text, role=self.role)
                messages: list[dict[str, Any]] = [
                    {"role": "user", "content": run.first_message(task)}]
                outcome = self._drive(parts.loop, parts.tools, system, messages, phases, state)
                run.finish_graph_note()
                path = trace_file(deps, task, self.name)
                export_trace(path, [parts.tracer], run_id=f"{task.case_id}:{self.name}",
                             arm=self.name)
                return v2_finish(parts.ctx, outcome, usage=meter.usage, trace_path=path,
                                 budget=task.budget, diag=diag, notes=self.report_notes(state))
            finally:
                parts.close()
                parts.tracer.shutdown()

    def _drive(self, loop: Any, tools: dict[str, BlueTool], system: str,
               messages: list[dict[str, Any]], phases: dict[str, Phase],
               state: PhasedRun) -> LoopOutcome:
        order = list(self.phase_order)
        i, number = 0, 0
        while True:
            phase = phases[order[i]]
            number += 1
            state.phase = phase.name
            if phase.name == "verify" and state.workspace is not None \
                    and state.scratch is not None:
                state.verify_entries += 1  # the code state the Verify guard must keep
                state.verify_base = copy_tree(
                    state.workspace, state.scratch / f"verify-{state.verify_entries}",
                    skip=SKIP_DIRS)
            allowed = [n for n in phase.tools if n in tools]
            messages = [*messages, {"role": "user",
                                    "content": _brief(phase, allowed, state, number)}]
            outcome: LoopOutcome = loop.run(system, messages, allowed, phase.exits)
            messages = outcome.messages
            if outcome.stopped_by != "phase_exit":
                return outcome  # submit, or budget / error / no_tool: stop here, whatever phase
            data = outcome.exit_data if isinstance(outcome.exit_data, dict) else {}
            state.artefacts.append({"phase": phase.name, "exit": outcome.exit_tool,
                                    "artefact": data.get("artefact")})
            if outcome.exit_tool == BACK_TO_PATCH:
                i = order.index("patch")
            else:
                i += 1  # a no-change Patch also goes on to Verify and Report (the verdict rule
                #        of the frozen arm still applies at submit)


def _brief(phase: Phase, allowed: list[str], state: PhasedRun, number: int) -> str:
    tools = ", ".join(allowed) if allowed else "none"
    exits = " or ".join(phase.exits)
    text = (f"Phase {number}: {phase.title}. Tools in this phase: {tools}. {phase.goal} "
            f"End this phase by calling {exits}.")
    if BACK_TO_PATCH in phase.exits:
        text += " You may go back to Patch once." if state.loopbacks < state.max_loopbacks \
            else " You can no longer go back to Patch."
    return text


# --------------------------------------------------------------------------- #
# A real code change at the cited line
# --------------------------------------------------------------------------- #

_KIND_TEXT = {
    "context": "is an unchanged context line of a changed hunk, not a changed line",
    "comment": "is a comment, blank or whitespace-only change, not a code change (an edit of "
               "only a comment's body, a docstring or a string literal's content is not a fix)",
    "none": "is not a line the diff changed"}


# --------------------------------------------------------------------------- #
# The graph relation behind a verified resolved_elsewhere
# --------------------------------------------------------------------------- #

ALTERNATIVES = ("patch the hit itself, or triage it `unsure` or `safe` with evidence")


def indexed(path: str) -> bool:
    """True if the file's language has a graph extractor."""
    return "." + path.rsplit(".", 1)[-1].lower() in LANG_OF_EXT if "." in path else False


def to_current(path: str, line: int, patches: list[FilePatch]) -> list[int]:
    """The line numbers ``line`` may mean in the CURRENT file: as given (the model cites the
    edited file), and the old-file number mapped through the hunks above it (a sweep hit was
    numbered before any edit)."""
    cands = [line]
    offset = 0
    for p in patches:
        if path not in (p.old_path, p.new_path):
            continue
        for h in p.hunks:
            if h.old_start + h.old_len <= line:
                offset += h.new_len - h.old_len
            elif h.old_start <= line < h.old_start + h.old_len:
                cands.append(h.new_start)
    if offset:
        cands.append(line + offset)
    return list(dict.fromkeys(c for c in cands if c >= 1))


def enclosing_all(graph: Graph, path: str, line: int) -> list[Node]:
    """Every graph node of ``path`` whose range holds ``line`` (functions, classes, nested
    functions and route registrations; a config key is one line), smallest first."""
    rank = {"guard": 0, "handler": 1, "repository": 1, "service": 1, "entity": 2, "dto": 2,
            "symbol": 3, "route": 4, "config": 5}
    holding = [n for n in graph.nodes.values()
               if n.path == path and n.line <= line <= max(n.end, n.line)]
    return sorted(holding, key=lambda n: (max(n.end, n.line) - n.line, rank.get(n.kind, 9),
                                          n.id))


def enclosing(graph: Graph, path: str, line: int) -> Node | None:
    """The smallest graph node of ``path`` whose range holds ``line``."""
    holding = enclosing_all(graph, path, line)
    return holding[0] if holding else None


def _ancestors(graph: Graph, node: Node, depth: int = RELATE_DEPTH) -> list[Node]:
    """``node`` and what reaches it along calls/routes_to in-edges (its handler and routes)."""
    seen = {node.id: node}
    frontier = [node.id]
    for _ in range(depth):
        nxt: list[str] = []
        for nid in frontier:
            for e in graph.in_edges(nid, ("calls", "routes_to")):
                if e.src not in seen and e.src in graph.nodes:
                    seen[e.src] = graph.nodes[e.src]
                    nxt.append(e.src)
        frontier = nxt
    return list(seen.values())


def _reach(graph: Graph, node: Node, kinds: tuple[str, ...], depth: int) -> set[str]:
    seen = {node.id}
    frontier = [node.id]
    for _ in range(depth):
        nxt: list[str] = []
        for nid in frontier:
            for e in graph.out_edges(nid, kinds):
                if e.dst not in seen and e.dst in graph.nodes:
                    seen.add(e.dst)
                    nxt.append(e.dst)
        frontier = nxt
    return seen


def verify_relation(ctx: ToolContext, code: CodeGraph | None, hit: tuple[str, int],
                    by: tuple[str, int], patches: list[FilePatch],
                    diff: str | None = None) -> str:
    """Why ``by`` (a changed line) resolves ``hit``, as a label, or ``refused: ...``.

    (a) ``by`` is a REAL code change of the current diff, in an existing file: an added line of
    code (or the old number of a removed line of code) in a hunk that changes code; not a
    comment or blank line, a whitespace-only, comment-only (a comment's body or a docstring
    included) or string-literal-only edit, or an unchanged context line of a hunk; and
    (b) it is related to the hit in the graph: the node enclosing the hit is the node enclosing
    ``by``; or ``by`` lies in a node the hit's handler reaches along ``calls``/``routes_to`` in
    at most 3 steps; or ``by`` lies in a ``guard`` node that guards the hit's route; or both reach
    a repository or entity defined at ``by``. When the language is not indexed or the graph is
    partial or unavailable, (b) cannot be verified and the entry is refused. A free-text
    justification never discharges a hit."""
    f_by, n_by = by
    alt = f"; {ALTERNATIVES}"
    try:
        target, _rel = ctx.resolve(f_by)
    except ToolError:
        return f"refused: {f_by} is outside the workspace{alt}"
    if not target.is_file():
        return f"refused: condition (a) failed: {f_by} is not an existing file{alt}"
    if not _changed(patches, f_by, n_by):
        return (f"refused: condition (a) failed: {f_by}:{n_by} is not a line in a changed hunk "
                f"of the diff{alt}")
    # the edited file's own text gives the exact state at each hunk (a docstring or block comment
    # body has no marker); a diff handed in by a caller may not match the workspace, so none then
    kind = changed_line_kind(
        workspace_diff(ctx)[0] if diff is None else diff, f_by, n_by,
        new_text=target.read_text(encoding="utf-8", errors="replace") if diff is None else None)
    if kind != "code":
        return f"refused: condition (a) failed: {f_by}:{n_by} {_KIND_TEXT[kind]}{alt}"
    if code is None or code.graph.status.startswith("unavailable"):
        return f"refused: condition (b) cannot be verified: the code graph is unavailable{alt}"
    if not indexed(hit[0]) or not indexed(f_by):
        return (f"refused: condition (b) cannot be verified: the language of "
                f"{hit[0] if not indexed(hit[0]) else f_by} is not indexed by the code graph"
                f"{alt}")
    graph = code.refresh()
    if graph.partial:
        return f"refused: condition (b) cannot be verified: the code graph is partial{alt}"
    hit_nodes = [n for c in to_current(hit[0], hit[1], patches)
                 if (n := enclosing(graph, hit[0], c)) is not None]
    by_all = [n for c in to_current(f_by, n_by, patches)
              for n in enclosing_all(graph, f_by, c)]  # nested functions: every holder
    by_nodes = list({n.id: n for n in by_all}.values())
    if not hit_nodes:
        return (f"refused: condition (b): no graph node encloses the hit {hit[0]}:{hit[1]}, "
                f"so no graph relation was found{alt}")
    if not by_nodes:
        return (f"refused: condition (b): no graph node encloses {f_by}:{n_by}, so no graph "
                f"relation was found{alt}")
    smallest_by = {n.id for c in to_current(f_by, n_by, patches)
                   if (n := enclosing(graph, f_by, c)) is not None}
    for hn in hit_nodes:
        if hn.id in smallest_by:
            return "same enclosing node"
    for hn in hit_nodes:
        ancestors = _ancestors(graph, hn)
        for bn in by_nodes:
            for anc in ancestors:  # the hit's handler (and what leads to it)
                if bn.id in _reach(graph, anc, ("calls", "routes_to"), RELATE_DEPTH):
                    return "reached from the hit's handler"
            if bn.kind == "guard":
                for anc in ancestors:
                    if anc.kind == "route":
                        chain = (anc.id, *(e.dst for e in graph.out_edges(anc.id, ("routes_to",))))
                        guards, _anon = queries.guards_on_path(graph, anc, tuple(chain))
                        if any(g.guard.id == bn.id for g in guards):
                            return "guard of the hit's route"
                    for e in graph.out_edges(anc.id, ("guarded_by",)):
                        if e.dst == bn.id:
                            return "guard of the hit's route"
            if bn.kind in ("repository", "entity"):
                for anc in ancestors:
                    if bn.id in _reach(graph, anc, ("calls", "touches"), RELATE_DEPTH + 1):
                        return "shared data access"
    return (f"refused: condition (b): no graph relation was found between the hit "
            f"{hit[0]}:{hit[1]} and the changed line {f_by}:{n_by} (not the same function, "
            f"not reached from the hit's handler, not a guard of its route, no shared data "
            f"access){alt}")


__all__ = ["NAME", "V2SweepArm", "V2_PHASES", "changed_line_kind", "enclosing",
           "verify_relation"]
