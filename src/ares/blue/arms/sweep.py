"""``ares-blue-sweep``: the phased arm plus a Sweep phase (task 4.3).

Design §4.3: between Root-cause and Patch, the agent turns its ``pattern`` into
concrete queries and triages every hit.

- ``sweep_query(regex, glob)`` runs the ``search`` tool's machinery
  (:func:`ares.blue.tools.fs.search_files`, same comment policy, caps and
  ReDoS-safe child) in ``complete`` mode: under ``stripped-first`` every
  strippable file is stripped (the raw prefilter only under time pressure, then
  marked partial). The HARNESS records the hits the model was SHOWN (QA3-4: the
  result fits the result cap; hits cut from it are not recorded, and the query
  is marked truncated), through the loop's ``on_tool_output`` hook
  (``ToolOutput.data``), never from model text.
- ``finish_sweep(triage)`` takes ``[{file, line, verdict, evidence}]`` with
  ``verdict`` one of ``same-bug``, ``safe``, ``unsure``. It is refused before any
  ``sweep_query`` ran, until every recorded hit is triaged (the refusal lists the
  untriaged hits), and (QA3-5) for an entry no query returned or a hit triaged
  twice. Its artefact records whether any query was capped, truncated or partial
  (V15).
- ``finish_patch`` is refused until every ``same-bug`` hit has a changed line
  within :data:`PATCH_WINDOW` lines of it in the workspace diff (old-file
  numbering, which is how the hits were numbered: Sweep has no edit tools), or
  (V10) is listed in ``resolved_elsewhere`` with the ``file:line`` of a changed
  line elsewhere in the diff that resolves it and a justification (both
  recorded in the Patch artefact); the refusal lists the unpatched hits.
  ``safe`` and ``unsure`` hits need no patch.

The triage is recorded on the ``finish_sweep`` span (``ares.triage``) and in
``harness_notes``, next to the phase artefacts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.arms.base import artefact_note, exit_output, json_attr
from ares.blue.arms.phased import (
    FINISH_PATCH,
    PHASES,
    FinishPatchArgs,
    Phase,
    PhasedArm,
    PhasedRun,
    _exit,
)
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


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hit: str = Field(min_length=3, description="The same-bug sweep hit, as file:line.")
    by: str = Field(min_length=3, description="file:line of the changed line that resolves "
                                              "it (a line inside a changed hunk).")
    justification: str = Field(min_length=1, description="Why that change fixes this hit.")


class SweepFinishPatchArgs(FinishPatchArgs):
    resolved_elsewhere: list[Resolution] = Field(
        default_factory=list,
        description="Same-bug hits fixed by a change that is not near them (e.g. a "
                    "shared helper): the hit, the changed line and why.")


class FinishSweepArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    triage: list[TriageEntry] = Field(description="One entry for every sweep_query hit.")


@dataclass
class SweepState:
    queries: list[dict[str, Any]] = field(default_factory=list)
    hits: set[tuple[str, int]] = field(default_factory=set)
    triage: list[dict[str, Any]] = field(default_factory=list)
    resolutions: list[dict[str, Any]] = field(default_factory=list)  # V10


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
                             {"pattern": a.regex, "glob": a.glob}),  # policy's default view
                             complete=True))
        finish = _exit(FINISH_SWEEP, "End Sweep with the triage of every sweep_query hit.",
                       FinishSweepArgs, lambda a: self._finish_sweep(ctx, state, a))
        patch = _exit(FINISH_PATCH, "End Patch (refused while the workspace diff is empty, "
                      "unless you give no_change_reason, or while a same-bug hit is "
                      "unpatched and not in resolved_elsewhere).",
                      SweepFinishPatchArgs, lambda a: self._patch(ctx, state, a))
        base = [t for t in super().phase_tools(ctx, state) if t.name != FINISH_PATCH]
        return [*base, patch, query, finish]

    def on_tool_output(self, state: PhasedRun) -> ToolOutputHook | None:
        sweep = _sweep(state)
        base = super().on_tool_output(state)

        def record(name: str, out: ToolOutput) -> ToolOutput | None:
            if name == SWEEP_QUERY:
                hits = [(str(h["path"]), int(h["line"])) for h in (out.data or ())]
                a = out.attributes
                sweep.queries.append({
                    "hits": len(hits), "capped": bool(a.get("ares.search_capped")),
                    "truncated": bool(a.get("ares.search_truncated")),
                    "partial": bool(a.get("ares.search_partial"))})
                sweep.hits.update(hits)  # only the hits the model was shown (QA3-4)
            return base(name, out) if base is not None else None

        return record

    def _finish_sweep(self, ctx: ToolContext, state: PhasedRun,
                      args: FinishSweepArgs) -> ToolOutput:
        sweep = _sweep(state)
        if not sweep.queries:
            raise ToolError(f"refused: run at least one {SWEEP_QUERY} before {FINISH_SWEEP}")
        entries: dict[tuple[str, int], dict[str, Any]] = {}
        dup: list[tuple[str, int]] = []
        for e in args.triage:
            try:
                _target, rel = ctx.resolve(e.file)
            except ToolError:
                rel = e.file  # reported below as not a sweep hit
            if (rel, e.line) in entries:
                dup.append((rel, e.line))
            entries[(rel, e.line)] = {**e.model_dump(), "file": rel}
        unknown = sorted(set(entries) - sweep.hits)  # QA3-5
        if unknown:
            raise ToolError(f"refused: {len(unknown)} triage entr(y/ies) are not sweep_query "
                            f"hits you were shown: {_listed(unknown)}; triage exactly the "
                            "hits")
        if dup:
            raise ToolError(f"refused: hit(s) triaged more than once: {_listed(sorted(dup))}; "
                            "give each hit one verdict")
        untriaged = sorted(sweep.hits - set(entries))
        if untriaged:
            raise ToolError(f"refused: {len(untriaged)} sweep hit(s) are not triaged: "
                            f"{_listed(untriaged)}")
        sweep.triage = [entries[k] for k in sorted(entries)]
        counts = {v: sum(1 for e in sweep.triage if e["verdict"] == v)
                  for v in ("same-bug", "safe", "unsure")}
        artefact = {"queries": len(sweep.queries), "hits": len(sweep.hits), **counts,
                    # V15: the sweep may have missed hits
                    "capped": any(q["capped"] for q in sweep.queries),
                    "truncated": any(q["truncated"] for q in sweep.queries),
                    "partial": any(q["partial"] for q in sweep.queries)}
        return exit_output(f"sweep triage recorded ({counts['same-bug']} same-bug hit(s) to "
                           "patch); the phase is complete.",
                           {"phase": "sweep", "artefact": artefact},
                           **{"ares.phase": "sweep", "ares.artefact": json_attr(artefact),
                              "ares.triage": json_attr(sweep.triage)})

    def patch_problems(self, ctx: ToolContext, state: PhasedRun,
                       args: FinishPatchArgs | None = None) -> list[str]:
        problems = super().patch_problems(ctx, state, args)
        if problems:
            return problems
        sweep = _sweep(state)
        sweep.resolutions = []
        same = sorted((e["file"], e["line"]) for e in sweep.triage
                      if e["verdict"] == "same-bug")
        if not same:
            return []
        diff, _ = workspace_diff(ctx)
        patches = parse_diff(diff) if diff else []
        unpatched = [(f, n) for f, n in same
                     if not any(f in (p.old_path, p.new_path) and (p.is_deleted or any(
                         h.touches(n - PATCH_WINDOW, n + PATCH_WINDOW) for h in p.hunks))
                         for p in patches)]
        given = args.resolved_elsewhere if isinstance(args, SweepFinishPatchArgs) else []
        bad: list[str] = []
        resolved: dict[tuple[str, int], dict[str, Any]] = {}
        for r in given:
            hit, by = _file_line(ctx, r.hit), _file_line(ctx, r.by)
            if hit is None or hit not in unpatched:
                bad.append(f"{r.hit} is not an unpatched same-bug hit")
            elif by is None or not _changed(patches, *by):
                bad.append(f"{r.by} is not a line in a changed hunk of the diff")
            else:
                resolved[hit] = {"hit": f"{hit[0]}:{hit[1]}", "by": f"{by[0]}:{by[1]}",
                                 "justification": r.justification}
        if bad:
            return ["resolved_elsewhere: " + "; ".join(bad)]
        left = [k for k in unpatched if k not in resolved]
        if left:
            return [f"{len(left)} same-bug hit(s) have no changed line within "
                    f"{PATCH_WINDOW} lines: {_listed(left)} (if a change elsewhere fixes "
                    "one, list it in resolved_elsewhere)"]
        sweep.resolutions = [resolved[k] for k in sorted(resolved)]
        return []

    def patch_artefact(self, state: PhasedRun, args: FinishPatchArgs) -> dict[str, Any]:
        res = _sweep(state).resolutions
        return {"resolved_elsewhere": res} if res else {}

    def report_notes(self, state: PhasedRun) -> list[str]:
        notes = super().report_notes(state)
        if _sweep(state).resolutions:
            notes.append(artefact_note("sweep resolved elsewhere", _sweep(state).resolutions))
        sweep = _sweep(state)
        if sweep.triage:
            notes.append(artefact_note("sweep triage", sweep.triage))
        return notes


def _file_line(ctx: ToolContext, ref: str) -> tuple[str, int] | None:
    """``file:line`` as a workspace-relative (file, line), or None."""
    path, sep, num = ref.strip().rpartition(":")
    if not sep or not num.isdigit() or int(num) < 1:
        return None
    try:
        _target, rel = ctx.resolve(path)
    except ToolError:
        return None
    return rel, int(num)


def _changed(patches: list[Any], path: str, line: int) -> bool:
    """``path:line`` is inside a changed hunk: a changed old-file line, or a line of
    the hunk's new-file range (the numbering the model sees after editing)."""
    for p in patches:
        if path not in (p.old_path, p.new_path):
            continue
        for h in p.hunks:
            if h.touches(line, line) or h.new_start <= line < h.new_start + max(h.new_len, 1):
                return True
    return False
