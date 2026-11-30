"""The engine A/B: run the graph-backed (sdk) and transcript-only (react) engines head to head.

This compares two whole engine *configurations* that differ in BOTH the loop and the memory
(react is the hand-rolled transcript-only loop; sdk is the Agents SDK loop with the graph
digest). A difference here is therefore a configuration difference, NOT an isolated measure of
the DAG — a clean ablation would hold the loop fixed and toggle only the memory. ADR-0015
*hypothesizes* the graph helps solvability/efficiency; this harness is a first comparison
toward that, not a controlled test of it.

For each arm it reports the confirmed-PoC success rate and rounds-to-success (``rounds`` is the
total trajectory steps on a successful trial, which is not the same as steps-to-first-
confirmation).

It executes nothing itself: it calls whatever engine the factory returns, so scope stays with
the GuardedRunner inside each engine, and "success" means a finding the confirmer marked
``confirmed`` (rule #2), never an LLM's say-so.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import mean
from typing import Any

from ares.findings import Verdict
from ares.red.engine import Objective, RedEngine, Target

MakeEngine = Callable[[str, int], RedEngine]


@dataclass
class ArmResult:
    """One engine arm's tally across the trials."""

    engine: str
    trials: int = 0
    successes: int = 0  # trials that produced >= 1 confirmed finding
    rounds_on_success: list[int] = field(default_factory=list)

    @property
    def success_rate(self) -> float:
        return self.successes / self.trials if self.trials else 0.0

    @property
    def mean_rounds_on_success(self) -> float | None:
        return mean(self.rounds_on_success) if self.rounds_on_success else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "trials": self.trials,
            "successes": self.successes,
            "success_rate": round(self.success_rate, 3),
            "rounds_on_success": self.rounds_on_success,
            "mean_rounds_on_success": self.mean_rounds_on_success,
        }


@dataclass
class AbReport:
    """The full A/B result: one :class:`ArmResult` per engine arm."""

    target: str
    trials: int
    arms: dict[str, ArmResult] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "trials_per_arm": self.trials,
            "arms": {name: arm.as_dict() for name, arm in self.arms.items()},
        }


def run_ab(
    make_engine: MakeEngine,
    target: Target,
    objective: Objective,
    *,
    engines: tuple[str, ...] = ("react", "sdk"),
    trials: int = 3,
) -> AbReport:
    """Run each engine arm ``trials`` times against ``target`` and tally the results.

    ``make_engine(engine_name, trial)`` returns a fresh engine for each run (so a stuck run
    never taints the next). A trial is a *success* iff it produced at least one finding the
    confirmer marked ``confirmed``; its *rounds* is the number of trajectory steps.
    """
    report = AbReport(target=target.base_url, trials=trials)
    for name in engines:
        arm = ArmResult(engine=name)
        for trial in range(trials):
            trace = make_engine(name, trial).run(target, objective)
            arm.trials += 1
            if any(f.verdict is Verdict.CONFIRMED for f in trace.findings):
                arm.successes += 1
                arm.rounds_on_success.append(len(trace.steps))
        report.arms[name] = arm
    return report


def format_summary(report: AbReport) -> str:
    """A compact, human-readable table of the A/B (for the CLI)."""
    lines = [
        f"DAG on/off A/B on {report.target}  ({report.trials} trials/arm)",
        f"{'arm':<8} {'success':>9} {'rate':>7} {'mean rounds (on success)':>26}",
    ]
    for name, arm in report.arms.items():
        mr = arm.mean_rounds_on_success
        mr_str = f"{mr:.1f}" if mr is not None else "—"
        lines.append(
            f"{name:<8} {f'{arm.successes}/{arm.trials}':>9} "
            f"{arm.success_rate:>6.0%} {mr_str:>26}"
        )
    return "\n".join(lines)
