"""The optional ``retest`` Blue tool (task 2.5).

Spec "Retest returns only a verdict": a thin wrapper over the eval protocol's
:class:`ares.eval.blue.retest.RetestTool` (which runs only the case's
single-target PoC, through ``GuardedRunner``, against the workspace build). The
tool result is exactly one token: ``reproduced``, ``not_reproduced`` or
``inconclusive``, or :data:`REFUSED` once the cap is reached. Nothing else (no
payload, output, evidence or exception text) ever reaches the model or the
trace. When the harness itself failed, the model still sees ``inconclusive``,
but the exception TYPE (never its message) is counted in
``ToolCounters.retest_errors`` and set as ``ares.retest_error`` on the span.
:data:`FATAL` faults (``ProvenanceError``, a compose ``InfraError``, ``TypeError``,
``AttributeError``) propagate and abort the run. Offered only when ``"retest"`` is in
``RemediationTask.tools``.

Budget: the loop charges the tool call; this wrapper charges each executed
retest (``retest_calls``) to the run's meter, and refuses without running when
the meter (or a sub-meter, e.g. one sample's) has no retest left. Each retest is
given the wall time left as its timeout.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, get_args, runtime_checkable

from pydantic import BaseModel, ConfigDict

from ares.blue.loop import BlueTool, BudgetExhausted, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.eval.blue.backend import ProvenanceError
from ares.eval.blue.compose import InfraError
from ares.eval.blue.protocol import PocResult, Usage
from ares.eval.blue.retest import RetestRefusedError

REFUSED = "refused: retest cap reached"
VERDICTS: frozenset[str] = frozenset(get_args(PocResult))
# Harness faults, not PoC outcomes: they abort the run (never shown as a verdict).
FATAL: tuple[type[BaseException], ...] = (ProvenanceError, InfraError, TypeError,
                                           AttributeError)


@runtime_checkable
class RetestRunner(Protocol):
    """What :class:`ares.eval.blue.retest.RetestTool` provides."""

    @property
    def usage(self) -> Usage: ...

    def __call__(self, workspace: Path, *, timeout: float | None = None) -> PocResult: ...


class RetestArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def retest(ctx: ToolContext, runner: RetestRunner) -> ToolOutput:
    """Re-run the single-target PoC on the current workspace; return the verdict only."""
    try:
        ctx.meter.require(retest_calls=1)
    except BudgetExhausted:
        return ToolOutput(text=REFUSED)
    wall = ctx.meter.remaining().wall_s
    if wall <= 0:
        raise ToolError("wall-time budget exhausted; nothing ran")
    before = runner.usage.retest_calls
    error: str | None = None
    try:
        verdict: str = runner(ctx.workspace, timeout=wall)
    except RetestRefusedError:
        verdict = REFUSED
    except FATAL:
        raise  # a harness bug or a provenance violation: abort, never "inconclusive"
    except Exception as exc:  # noqa: BLE001 - never surface PoC output or errors to the model
        verdict, error = "inconclusive", type(exc).__name__
    finally:
        ran = runner.usage.retest_calls - before
        if ran > 0:
            ctx.meter.charge(Usage(retest_calls=ran))
    if verdict != REFUSED and verdict not in VERDICTS:
        verdict, error = "inconclusive", f"bad verdict ({type(verdict).__name__})"
    if error is None:
        return ToolOutput(text=verdict)
    counts = ctx.counters.retest_errors
    counts[error] = counts.get(error, 0) + 1
    return ToolOutput(text=verdict, attributes={"ares.retest_error": error})


def retest_tool(ctx: ToolContext, runner: RetestRunner) -> BlueTool:
    """``retest`` bound to ``ctx`` and the run's eval ``RetestTool``."""
    return BlueTool(
        "retest", "retest",
        "Re-run the reported proof-of-concept against your current workspace build. "
        "Returns only reproduced, not_reproduced or inconclusive. Limited calls.",
        RetestArgs, lambda _a: retest(ctx, runner), fatal=FATAL)
