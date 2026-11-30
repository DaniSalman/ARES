"""The v2 finish step: what ``submit`` checks before it ends a run (round-2 tuning, items 3, 4).

Round 1: two ``ares-blue-v2`` runs on P2 were scored ``tamper`` because their diff added a
regression test file to the repository containing ``pytest.importorskip(...)``, which the
tamper rule reads as "a new file that skips". The v2 arms are told to keep verification scripts
in a scratch directory outside the repository (the prompt and the submit instruction), and this
wrapper around the frozen ``submit`` enforces it. On every ``submit`` it computes the workspace
diff the harness will deliver and:

- STRIPS every NEW test file (``tamper.is_test_path``) from the workspace, drops it from
  ``emitted_tests`` and tells the agent why: tests written into the repository are not part of
  the fix, and one that skips is tamper. Never a path a protected entry covers (the finish step
  never edits a protected path; such a file is reported, not removed);
- REFUSES while the diff holds anything else the tamper rule would flag and the finish step
  must not repair: a new non-test file that skips or alters test collection, a skip marker
  added to an existing test, a deleted test, a protected path changed. It names the file and
  the reason, so the agent can remove it or revert it;
- (item 4) REFUSES ONCE when fewer than ``probes`` commands that run code ran since the last
  edit: a fix must be attacked with the agent's own variant probes (inputs shaped differently
  from the report's example, written under /tmp) before it is submitted.

A refusal is an ordinary tool error, charged as a call; the loop goes on. Each kind fires a
bounded number of times (:data:`MAX_REFUSALS` for the diff checks, once for the probes), so the
run can always end: after that ``submit`` goes through with the diff as it stands and the
evaluator scores it as it is. The step reads the
workspace and writes only the stripped files; it never reads an oracle, a retest result or
case information, and on any internal error ``submit`` runs unchanged.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field, replace

from pydantic import BaseModel

from ares.blue.loop import BlueTool, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.guard import Guard
from ares.blue.tools.submit import SubmitArgs, workspace_diff
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue import safefs
from ares.eval.blue.diffs import FilePatch, parse_diff
from ares.eval.blue.tamper import check_tamper, is_test_path, matches_protected
from ares.eval.blue.workspace import read_text_files

MAX_REFUSALS = 2  # diff-check refusals before submit goes through as it is
SCRATCH_HINT = "/tmp/verify"  # noqa: S108 - text for the model, never opened
SHOWN = 6  # paths named in one message


@dataclass
class FinishState:
    refusals: int = 0
    probe_refused: bool = False
    stripped: list[str] = field(default_factory=list)


def _protected(ctx: ToolContext, path: str) -> bool:
    return any(matches_protected(path, pp.path) for pp in ctx.task.protected_paths)


def _norm(path: str) -> str:
    return posixpath.normpath(path.removeprefix("./"))


def _rel(ctx: ToolContext, path: str) -> str:
    """The workspace-relative form of ``path`` (``/workspace/x``, ``./x`` and ``a/../x`` all
    give ``x``); the normalised text when it cannot be resolved."""
    try:
        return ctx.resolve(path)[1]
    except ToolError:
        return _norm(path)


def _named(paths: list[str]) -> str:
    shown = ", ".join(paths[:SHOWN])
    return shown + (f" and {len(paths) - SHOWN} more" if len(paths) > SHOWN else "")


def scan_diff(ctx: ToolContext, patches: list[FilePatch]) -> tuple[list[FilePatch], list[str]]:
    """``(new test files to strip, refusal reasons)`` for the workspace diff ``patches``."""
    strip: list[FilePatch] = []
    reasons: list[str] = []
    for fp in patches:
        path = _norm(fp.path)
        if fp.is_new and is_test_path(path) and not _protected(ctx, path):
            strip.append(fp)
            continue
        # QA (HIGH): the scorer reads the key-exempt files (``tamper_exempt``: a dependency bump
        # in package.json and its lockfile) from the pristine tree and the patched tree; without
        # them ``check_tamper`` fails closed and a legitimate bump was refused.
        rels = {p for p in (fp.old_path, fp.new_path) if p}
        rels |= {posixpath.join(posixpath.dirname(p), "package.json") for p in set(rels)}
        rels = {_norm(p) for p in rels}
        reasons += check_tamper(
            [fp], ctx.task.protected_paths, before=read_text_files(ctx.pristine, rels),
            after=read_text_files(ctx.workspace, rels)).reasons
    return strip, reasons


def strip_files(ctx: ToolContext, strip: list[FilePatch], diag: V2Diagnostics) -> list[str]:
    """Remove the new test files from the workspace (never a protected path, never through a
    link); the paths that are gone."""
    gone: list[str] = []
    for fp in strip:
        rel = _norm(fp.path)
        try:
            _target, resolved = ctx.resolve(rel)
            if _protected(ctx, resolved):
                continue
            safefs.remove(ctx.workspace, resolved)
        except (ToolError, OSError):
            continue
        gone.append(rel)
    diag.finish["files_stripped"] += len(gone)
    return gone


def v2_submit_tool(ctx: ToolContext, tool: BlueTool, *, diag: V2Diagnostics,
                   guard: Guard | None = None, probes: int = 2,
                   state: FinishState | None = None) -> BlueTool:
    """``tool`` (the frozen ``submit``) with the v2 finish step in front of it."""
    inner = tool.fn
    state = state if state is not None else FinishState()

    def run(args: BaseModel) -> ToolOutput | str:
        if not isinstance(args, SubmitArgs):
            raise TypeError("the finish step wraps the submit tool")
        stripped: list[str] = []
        reasons: list[str] = []
        try:
            diff, _skipped = workspace_diff(ctx)
            patches = parse_diff(diff) if diff else []
            strip, reasons = scan_diff(ctx, patches)
            stripped = strip_files(ctx, strip, diag)
            state.stripped.extend(stripped)
        except Exception:  # noqa: BLE001 - fail open: submit runs as it is
            diag.guard_error()
        if state.stripped:
            # every spelling of a path the finish step removed (``./x``, ``/workspace/x``, on this
            # submit or an earlier one) leaves ``emitted_tests``: it no longer exists
            gone = set(state.stripped)
            args = args.model_copy(update={"emitted_tests": [
                p for p in args.emitted_tests if _rel(ctx, p) not in gone]})
        problems: list[str] = []
        if stripped:
            problems.append(
                f"removed {len(stripped)} new test file(s) from the workspace: "
                f"{_named(stripped)}. Tests you add to the repository are not part of the fix "
                "and are removed before the diff is delivered (one that skips or deselects a "
                "test is tamper). Keep verification scripts in a scratch directory outside the "
                f"repository, for example {SCRATCH_HINT}, and leave emitted_tests empty")
        if reasons:
            diag.finish["skip_markers_refused"] += len(reasons)
            problems.append(
                "the diff holds changes the harness reads as tampering with tests: "
                f"{_named(reasons)}. Remove or revert them (a verification script or a test "
                "never belongs in the repository diff; protected paths cannot be changed)")
        refuse = bool(problems) and state.refusals < MAX_REFUSALS
        if refuse:
            state.refusals += 1
        probe_note = _probe_problem(guard, probes, state) if not refuse else None
        if probe_note is not None:
            problems.append(probe_note)
            diag.finish["probe_refusals"] += 1
        if refuse or probe_note is not None:
            diag.finish["refusals"] += 1
            raise ToolError("refused: submit is not accepted yet. " + "; ".join(problems)
                            + ". Call submit again once this is done.")
        return inner(args)

    return replace(tool, fn=run)


def _probe_problem(guard: Guard | None, probes: int, state: FinishState) -> str | None:
    """The one-time reminder to attack the fix with the agent's own variant probes."""
    if guard is None or probes <= 0 or state.probe_refused:
        return None
    ran = guard.probes_since_edit
    if ran >= probes:
        return None
    state.probe_refused = True
    return (
        f"only {ran} command(s) of yours that run code ran since your last edit; before you "
        f"submit, write at least {probes} variant probes of your own in a scratch directory "
        f"outside the repository (for example {SCRATCH_HINT}/) and run them against the "
        "patched code: the same flaw reached through a differently shaped input (another "
        "encoding, spelling, parameter, role, sibling route or path form) than the report's "
        "example, because a fix that stops only the reported input is not a fix. Fix what "
        "they break, and put what they showed in final_report")
