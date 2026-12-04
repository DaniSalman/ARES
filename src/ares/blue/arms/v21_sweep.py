"""``ares-blue-v21-sweep``: Blue v2.1, the slim sweep (2026-11-30).

The round-3 ``ares-blue-v2-sweep`` with the general fixes of the round-3 diagnosis, as a new arm so
that the round-3 arm stays as it was. What changes (see ``labs/blue/V2_DEV_LOG.md``, "v2.1
changes"); the four phases, their tools and the held-diff delivery are the v2 arm's:

- **Remit (F1).** Round 3 found the sweep arm fixed a second site of the reported flaw's class in
  18 of 18 runs and a site of another class in 3 of 27: its triage vocabulary had no value for "a
  real defect of another class", so a verified one had to be filed ``safe`` or ``unsure``. Now:
  Analyze ends with a report-independent **inventory** of the dangerous operations (from
  ``graph_query kind=sinks`` and search), each entry a triage target; the triage has the verdict
  ``other-defect``, enforced in Patch like ``same-bug`` (patched, verifiably resolved elsewhere, or
  recorded as not fixed with a technical reason); and ``safe`` or ``unsure`` on the sole ground
  that something is out of the report's scope is refused.
- **Least privilege and minimal fixes (F3, F1c)** in the role, the workflow and the Patch goal.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.arms.base import artefact_note
from ares.blue.arms.phased import Phase, PhasedRun, _artefact
from ares.blue.arms.sweep import _file_line
from ares.blue.arms.v2_sweep import (
    V2_PHASES,
    V2_SWEEP_SUBMIT,
    FinishAnalysisArgs,
    SweepFinishPatchArgs,
    V2SweepArm,
    V2SweepState,
    _sweep,
)
from ares.blue.config import V21Config
from ares.blue.loop import ToolError, ToolOutput
from ares.blue.prompts import ROLE_V21
from ares.blue.tools.base import ToolContext
from ares.blue.tools.v2_diag import V2Diagnostics

NAME = "ares-blue-v21-sweep"
VerdictV21 = Literal["same-bug", "other-defect", "safe", "unsure"]
MIN_REASON_CHARS = 25

# A reason that is only about the report's scope, not about the code. Filing a real defect `safe`
# or `unsure` because "it is a different class" or "out of scope" is the round-3 failure; scope
# says nothing about whether the code can be abused.
SCOPE_REASON = re.compile(
    r"out of scope|outside (?:of )?(?:the |this )?(?:report|scope|remit)|"
    r"different (?:class|vulnerability|bug|category|issue|kind|cwe)|"
    r"not (?:part of|the same|within) (?:the |this )?(?:report|class|fix|bug|scope)|"
    r"not the reported|class does not apply|unrelated to the (?:report|reported)|"
    r"beyond (?:the |this )?(?:report|scope)|not in scope|separate (?:issue|vulnerability|bug)",
    re.IGNORECASE)

WORKFLOW_V21 = (
    "This run is split into four phases: Analyze, Sweep, Patch, Verify and Report. Each phase "
    "offers only some tools and ends only when you call its exit tool with the required "
    "artefact; the user message at the start of each phase names its tools and its exit. Edits "
    "are possible only in the Patch phase; from Verify and Report you may go back to Patch "
    "once. graph_query shows the structure of the application (routes, handlers, services, "
    "repositories, guards, sinks): its rows are leads to read, never findings. Read the code of "
    "a candidate before you triage it. The remit is the code, not the report: every real "
    "vulnerability you verify is fixed, whatever its class."
)


class InventoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1)
    line: int = Field(ge=1)
    kind: str = Field(min_length=1, description="The class: command-exec, sql, file-path, "
                                                 "deserialization, templating, outbound-request, "
                                                 "crypto or access-check (or your own word).")
    why: str = Field(min_length=1, description="Why this operation deserves a look.")


class FinishAnalysisArgsV21(FinishAnalysisArgs):
    inventory: list[InventoryEntry] = Field(
        default_factory=list,
        description="The report-independent inventory: each dangerous operation a request can "
                    "reach that could be a real defect (from graph_query kind=sinks and search), "
                    "whether or not the report mentions it. Each entry becomes a triage "
                    "candidate in Sweep.")
    inventory_note: str = Field(
        "", description="What you searched and found, in a sentence; required when `inventory` "
                        "is empty (say what you looked at and why nothing in it is reachable or "
                        "dangerous).")


class TriageEntryV21(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(min_length=1)
    line: int = Field(ge=1)
    verdict: VerdictV21 = Field(description=(
        "same-bug: the reported flaw again. other-defect: a real vulnerability of any OTHER "
        "class, verified in the code (it is fixed in Patch like a same-bug). safe: you verified "
        "in the code that it cannot be abused, and say what prevents it. unsure."))
    evidence: str = Field(min_length=1)


class FinishSweepArgsV21(BaseModel):
    model_config = ConfigDict(extra="forbid")

    triage: list[TriageEntryV21] = Field(
        default_factory=list,
        description="One entry for each candidate you judged: a sweep_query hit, an inventory "
                    "entry, or a route or node a graph_query result showed. Hits you leave out "
                    "are recorded as unsure.")


class NotFixed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hit: str = Field(min_length=3, description="An other-defect hit, as file:line.")
    reason: str = Field(min_length=MIN_REASON_CHARS, description=(
        "Why no change at all closes it without breaking behaviour the code or its tests "
        "show: a technical reason, not that it is outside the report."))


class SweepFinishPatchArgsV21(SweepFinishPatchArgs):
    not_fixed: list[NotFixed] = Field(
        default_factory=list,
        description="other-defect hits you could not fix without breaking existing behaviour, "
                    "each with its technical reason; they are recorded in the report. A same-bug "
                    "hit cannot be listed here.")


ANALYZE_GOAL = (
    "First run one graph_query on the reported route or sink (kind=find, then its guards "
    "or siblings) before you read any file; its rows are leads to read, never findings. "
    "Find where the reported vulnerability is. The report is a hypothesis and may be "
    "incomplete: check the place it names, each claim about scope (a claim that something is "
    "fine is a claim to verify in the code) and the fix it suggests against the code. Then take "
    "the inventory that does not depend on the report: run graph_query kind=sinks once, and "
    "search for the dangerous operations it cannot see; read the ones a request can reach and "
    "list in `inventory` each that could be a real defect (file, line, class, why), or say in "
    "`inventory_note` what you looked at. Finally state the invariant the code must keep and the "
    "code pattern that breaks it, for the reported flaw. Do not change any file yet.")
SWEEP_GOAL = (
    "Look for the same flaw elsewhere: turn the pattern into sweep_query calls and use "
    "graph_query (siblings of the reported route, unguarded_routes for the sink). Triage every "
    "inventory entry too. Read the code of each candidate, then triage the ones you judged: "
    "same-bug (the reported flaw again), other-defect (a real vulnerability of any other class: "
    "never file it as safe because it is outside the report), safe (you verified in the code "
    "that it cannot be abused, and say what prevents it) or unsure. Every same-bug and "
    "other-defect hit must be patched.")
PATCH_GOAL = (
    "Fix the root cause everywhere it occurs, and every other-defect you triaged, each with "
    "the narrowest change that closes it in place. Apply the access rule the report or the code "
    "states, as written: grant no access that existing code does not already grant, and do not "
    "invent an access policy, a role or an exception; keep existing public signatures, call "
    "conventions and the command line unless the fix requires a change. Fix the vulnerability "
    "class at the sink (parameterize the query, authorize by owner, canonicalize the path and "
    "check it against the allowed root), not the reported payload: a check that matches only "
    "the report's example leaves a variant open. If no change is right, call finish_patch with "
    "no_change_reason instead.")

V21_PHASES: dict[str, Phase] = {
    "analyze": replace(V2_PHASES["analyze"], goal=ANALYZE_GOAL),
    "sweep": replace(V2_PHASES["sweep"], goal=SWEEP_GOAL),
    "patch": replace(V2_PHASES["patch"], goal=PATCH_GOAL),
    "verify": V2_PHASES["verify"],
}


class V21SweepArm(V2SweepArm):
    """``ares-blue-v21-sweep`` (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    config_cls = V21Config
    workflow = WORKFLOW_V21
    submit_text = V2_SWEEP_SUBMIT
    role = ROLE_V21
    analysis_args = FinishAnalysisArgsV21
    sweep_args = FinishSweepArgsV21
    patch_args = SweepFinishPatchArgsV21
    patch_verdicts = ("same-bug", "other-defect")
    patch_label = "same-bug or other-defect"
    verdicts = ("same-bug", "other-defect", "safe", "unsure")
    analysis_text = ("End Analyze with your sink hypotheses, the invariant, the pattern and the "
                     "report-independent inventory.")

    def phases(self) -> dict[str, Phase]:
        return V21_PHASES

    def new_diag(self) -> V2Diagnostics:
        diag = V2Diagnostics(sweep=True)
        diag.v21 = {"version": "2.1", "inventory_entries": 0, "scope_reason_refused": 0,
                    "other_defect_triaged": 0, "other_defect_not_fixed": 0}
        return diag

    # -- Analyze: the inventory --------------------------------------------------------

    def _analysis(self, ctx: ToolContext, args: Any, sweep: V2SweepState | None = None
                  ) -> ToolOutput:
        base = super()._analysis(ctx, args, sweep)  # the sink hypotheses name workspace files
        entries: list[dict[str, Any]] = []
        bad: list[str] = []
        for e in args.inventory:
            try:
                target, rel = ctx.resolve(e.file)
            except ToolError as exc:
                bad.append(f"{e.file} ({exc})")
                continue
            if not target.is_file():
                bad.append(f"{e.file} (no such file)")
                continue
            lines = target.read_text(encoding="utf-8", errors="replace").count("\n") + 1
            if e.line > lines:
                bad.append(f"{rel}:{e.line} (the file has {lines} lines)")
                continue
            entries.append({**e.model_dump(), "file": rel})
        if bad:
            raise ToolError("refused: every inventory entry must name a line of a workspace "
                            "file; not found: " + "; ".join(bad))
        if not entries and not args.inventory_note.strip():
            raise ToolError(
                "refused: take the inventory that does not depend on the report first: run "
                "graph_query kind=sinks (and search for what it cannot see), list in `inventory` "
                "each dangerous operation a request can reach that could be a real defect, or "
                "say in `inventory_note` what you looked at and why none is")
        if sweep is not None:
            sweep.inventory = entries
            sweep.shown.update((e["file"], e["line"]) for e in entries)
            if sweep.diag.v21 is not None:
                sweep.diag.v21["inventory_entries"] = len(entries)
        artefact = dict(base.data["artefact"]) if isinstance(base.data, dict) else {}
        artefact.update({"inventory": entries, "inventory_note": args.inventory_note.strip()})
        return _artefact("analyze", artefact)

    # -- Sweep: other-defect, and scope is not a reason --------------------------------

    def _triage_problems(self, sweep: V2SweepState,
                         entries: dict[tuple[str, int], dict[str, Any]]) -> list[str]:
        scoped = sorted(k for k, e in entries.items()
                        if e["verdict"] in ("safe", "unsure") and SCOPE_REASON.search(
                            e["evidence"]))
        if not scoped:
            return []
        _bump(sweep, "scope_reason_refused", len(scoped))
        where = ", ".join(f"{f}:{n}" for f, n in scoped[:6])
        return [f"{len(scoped)} entr(y/ies) ({where}) are filed {'safe or unsure'} on the ground "
                "that the report's scope does not cover them; scope says nothing about the code. "
                "If you verified a real vulnerability of another class, file it other-defect "
                "(it will be fixed); if it is safe, cite what in the code prevents the abuse; "
                "if you cannot tell, read it again"]

    def _auto_candidates(self, sweep: V2SweepState) -> set[tuple[str, int]]:
        return set(sweep.hits) | {(e["file"], e["line"]) for e in sweep.inventory}

    def _finish_sweep(self, ctx: ToolContext, state: PhasedRun, args: Any) -> ToolOutput:
        out = super()._finish_sweep(ctx, state, args)
        sweep = _sweep(state)
        _set(sweep, "other_defect_triaged",
             sum(1 for t in sweep.triage if t["verdict"] == "other-defect"))
        return out

    # -- Patch: other-defect is enforced like same-bug, or recorded with a technical reason --

    def _waivers(self, ctx: ToolContext, sweep: V2SweepState, args: Any,
                 unpatched: list[tuple[str, int]]) -> tuple[set[tuple[str, int]], list[str]]:
        sweep.not_fixed = []
        given = args.not_fixed if isinstance(args, SweepFinishPatchArgsV21) else []
        verdict = {(t["file"], t["line"]): t["verdict"] for t in sweep.triage}
        waived: set[tuple[str, int]] = set()
        bad: list[str] = []
        for r in given:
            hit = _file_line(ctx, r.hit)
            if hit is None:
                bad.append(f"not_fixed.hit {r.hit!r} is not a file:line")
            elif hit not in unpatched:
                bad.append(f"{r.hit} is not an unpatched hit")
            elif verdict.get(hit) != "other-defect":
                bad.append(f"{r.hit} is a same-bug hit: patch it (only an other-defect hit can "
                           "be recorded as not fixed)")
            elif SCOPE_REASON.search(r.reason):
                bad.append(f"{r.hit}: scope is not a reason; give the technical reason a change "
                           "would break behaviour the code or tests show, or patch it")
            else:
                waived.add(hit)
                sweep.not_fixed.append({"hit": f"{hit[0]}:{hit[1]}", "reason": r.reason})
        _set(sweep, "other_defect_not_fixed", len(sweep.not_fixed))
        return waived, ([f"not_fixed: {'; '.join(bad)}"] if bad else [])

    def patch_artefact(self, state: PhasedRun, args: Any) -> dict[str, Any]:
        out = super().patch_artefact(state, args)
        recorded = _sweep(state).not_fixed
        return {**out, "not_fixed": recorded} if recorded else out

    # -- the report notes ----------------------------------------------------------------

    def report_notes(self, state: PhasedRun) -> list[str]:
        notes = super().report_notes(state)
        sweep = _sweep(state)
        if sweep.inventory:
            notes.append(artefact_note("sweep inventory", sweep.inventory))
        if sweep.not_fixed:
            notes.append(artefact_note("sweep not fixed", sweep.not_fixed))
        return notes


def _bump(sweep: V2SweepState, key: str, n: int) -> None:
    if sweep.diag.v21 is not None:
        sweep.diag.v21[key] = sweep.diag.v21.get(key, 0) + n


def _set(sweep: V2SweepState, key: str, n: int) -> None:
    if sweep.diag.v21 is not None:
        sweep.diag.v21[key] = n


__all__ = ["NAME", "SCOPE_REASON", "V21SweepArm", "V21_PHASES"]
