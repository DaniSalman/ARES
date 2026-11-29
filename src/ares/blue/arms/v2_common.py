"""What the two v2 arms share: the held-diff delivery at a limit stop (design §7, task 4.1).

The v2 arms show the model NO budget information (no remaining-calls or tokens line, no
reserve, no statement of a limit), reserve nothing, enter no closing mode and submit nothing on
the model's behalf. When the wall-clock limit or a safety ceiling is reached before the model
submits, the loop ends on its own budget check and the arm delivers the workspace diff as it
stands: ``harness_notes`` gets one ``limit_stop: <kind>`` line, ``final_report`` stays empty and
``finding_verdict`` stays ``None``, exactly as for the frozen arms. This module uses no model
call, no tool call and no budget: it reads the workspace through the frozen result builder. It
never selects, reverts or repairs the diff and never touches ``retest``, an oracle or case
information.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from ares.blue.arms.base import finish_result
from ares.blue.loop import LoopOutcome
from ares.blue.tools.base import ToolContext, ToolCounters
from ares.blue.tools.submit import Submission
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.protocol import Budget, RemediationResult, Usage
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
