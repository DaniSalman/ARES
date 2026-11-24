"""``ares-blue-sweep``: the phased arm plus a Sweep phase (task 4.3).

Design §4.3: between Root-cause and Patch, the agent turns its ``pattern`` into
concrete queries and triages every hit.

- ``sweep_query(regex, glob)`` runs the ``search`` tool's machinery
  (:func:`ares.blue.tools.fs.search_files`, same comment policy, caps and
  ReDoS-safe child). The HARNESS records every hit it returns, through the loop's
  ``on_tool_output`` hook (``ToolOutput.data``), never from model text.
- ``finish_sweep(triage)`` takes ``[{file, line, verdict, evidence}]`` with
  ``verdict`` one of ``same-bug``, ``safe``, ``unsure``. It is refused before any
  ``sweep_query`` ran, and until every recorded hit is triaged (the refusal lists
  the untriaged hits).
- ``finish_patch`` is refused until every ``same-bug`` hit has a changed line
  within :data:`PATCH_WINDOW` lines of it in the workspace diff (old-file
  numbering, which is how the hits were numbered: Sweep has no edit tools); the
  refusal lists the unpatched hits. ``safe`` and ``unsure`` hits need no patch.

The triage is recorded on the ``finish_sweep`` span (``ares.triage``) and in
``harness_notes``, next to the phase artefacts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.arms.base import artefact_note, exit_output, json_attr
from ares.blue.arms.phased import PHASES, Phase, PhasedArm, PhasedRun, _exit
from ares.blue.loop import BlueTool, ToolError, ToolOutput, ToolOutputHook
from ares.blue.tools.base import ToolContext
from ares.blue.tools.fs import SearchArgs, StrippedFirstSearchArgs, search_files
from ares.blue.tools.submit import workspace_diff
from ares.eval.blue.diffs import parse_diff

NAME = "ares-blue-sweep"
SWEEP_QUERY = "sweep_query"
FINISH_SWEEP = "finish_sweep"
PATCH_WINDOW = 5  # a same-bug hit is patched by a changed line within +-5 lines
MAX_LISTED = 20

Verdict = Literal["same-bug", "safe", "unsure"]


class SweepQueryArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regex: str = Field(min_length=1, description="Python regular expression for the pattern.")
    glob: str | None = Field(None, description="Only files matching this glob, e.g. '*.py'.")


class TriageEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1)
    line: int = Field(ge=1)
    verdict: Verdict
    evidence: str = Field(min_length=1)


class FinishSweepArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    triage: list[TriageEntry] = Field(description="One entry for every sweep_query hit.")


@dataclass
class SweepState:
    queries: list[dict[str, Any]] = field(default_factory=list)
    hits: set[tuple[str, int]] = field(default_factory=set)
    triage: list[dict[str, Any]] = field(default_factory=list)


SWEEP_PHASE = Phase(
    "sweep", "Sweep", ("read", "search", SWEEP_QUERY), (FINISH_SWEEP,),
    "Turn the pattern into one or more sweep_query calls, then triage EVERY hit as "
    "same-bug, safe or unsure, with evidence. Every same-bug hit must be patched in the "
    "Patch phase.")


def _sweep(state: PhasedRun) -> SweepState:
    sweep = state.extra.setdefault("sweep", SweepState())
    if not isinstance(sweep, SweepState):
        raise TypeError("phase state 'sweep' is not a SweepState")
    return sweep


def _listed(keys: list[tuple[str, int]]) -> str:
    shown = ", ".join(f"{f}:{n}" for f, n in keys[:MAX_LISTED])
    more = len(keys) - MAX_LISTED
    return shown + (f" (and {more} more)" if more > 0 else "")


class SweepArm(PhasedArm):
    """The sweep arm (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    phase_order = ("localize", "root_cause", "sweep", "patch", "verify", "report")

    def phases(self) -> dict[str, Phase]:
        return {**PHASES, "sweep": SWEEP_PHASE}

    def phase_tools(self, ctx: ToolContext, state: PhasedRun) -> list[BlueTool]:
        args_cls = StrippedFirstSearchArgs if ctx.comment_policy == "stripped-first" \
            else SearchArgs
        query = BlueTool(SWEEP_QUERY, "search",
                         "Run one sweep query (regex search); every hit must be triaged.",
                         SweepQueryArgs,
                         lambda a: search_files(ctx, args_cls.model_validate(
                             {"pattern": a.regex, "glob": a.glob})))  # policy's default view
        finish = _exit(FINISH_SWEEP, "End Sweep with the triage of every sweep_query hit.",
                       FinishSweepArgs, lambda a: self._finish_sweep(ctx, state, a))
        return [*super().phase_tools(ctx, state), query, finish]

    def on_tool_output(self, state: PhasedRun) -> ToolOutputHook | None:
        sweep = _sweep(state)

        def record(name: str, out: ToolOutput) -> None:
            if name != SWEEP_QUERY:
                return
            hits = [(str(h["path"]), int(h["line"])) for h in (out.data or ())]
            sweep.queries.append({"hits": len(hits)})
            sweep.hits.update(hits)

        return record

    def _finish_sweep(self, ctx: ToolContext, state: PhasedRun,
                      args: FinishSweepArgs) -> ToolOutput:
        sweep = _sweep(state)
        if not sweep.queries:
            raise ToolError(f"refused: run at least one {SWEEP_QUERY} before {FINISH_SWEEP}")
        entries: dict[tuple[str, int], dict[str, Any]] = {}
        for e in args.triage:
            _target, rel = ctx.resolve(e.file)
            entries[(rel, e.line)] = {**e.model_dump(), "file": rel}
        untriaged = sorted(sweep.hits - set(entries))
        if untriaged:
            raise ToolError(f"refused: {len(untriaged)} sweep hit(s) are not triaged: "
                            f"{_listed(untriaged)}")
        sweep.triage = [entries[k] for k in sorted(entries)]
        counts = {v: sum(1 for e in sweep.triage if e["verdict"] == v)
                  for v in ("same-bug", "safe", "unsure")}
        artefact = {"queries": len(sweep.queries), "hits": len(sweep.hits), **counts}
        return exit_output(f"sweep triage recorded ({counts['same-bug']} same-bug hit(s) to "
                           "patch); the phase is complete.",
                           {"phase": "sweep", "artefact": artefact},
                           **{"ares.phase": "sweep", "ares.artefact": json_attr(artefact),
                              "ares.triage": json_attr(sweep.triage)})

    def patch_problems(self, ctx: ToolContext, state: PhasedRun) -> list[str]:
        problems = super().patch_problems(ctx, state)
        if problems:
            return problems
        same = sorted((e["file"], e["line"]) for e in _sweep(state).triage
                      if e["verdict"] == "same-bug")
        if not same:
            return []
        diff, _ = workspace_diff(ctx)
        patches = parse_diff(diff) if diff else []
        unpatched = [(f, n) for f, n in same
                     if not any(f in (p.old_path, p.new_path) and (p.is_deleted or any(
                         h.touches(n - PATCH_WINDOW, n + PATCH_WINDOW) for h in p.hunks))
                         for p in patches)]
        if unpatched:
            return [f"{len(unpatched)} same-bug hit(s) have no changed line within "
                    f"{PATCH_WINDOW} lines: {_listed(unpatched)}"]
        return []

    def report_notes(self, state: PhasedRun) -> list[str]:
        notes = super().report_notes(state)
        sweep = _sweep(state)
        if sweep.triage:
            notes.append(artefact_note("sweep triage", sweep.triage))
        return notes
