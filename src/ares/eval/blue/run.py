"""The ``ares eval blue`` run loop (task 6.2).

Order of operations (spec "Scope-guarded evaluation execution", "Oracle
self-validation", "Uniform arm protocol"):

1. the sandbox egress self-test; a failure aborts before any scored run;
2. oracle self-validation; failing cases are excluded and listed;
3. for every arm, scorable case, exposure and repetition: a fresh workspace
   (refused if it leaks an answer), the identical ``RemediationTask``, the arm's
   ``RemediationResult``, then every oracle through the executor with
   ``provenance="arm"`` (so the executor must have a sandbox backend);
4. the JSONL run records and the JSON/Markdown summary (:mod:`report`).

A run the executor does not score (scope refusal or an infrastructure error)
aborts the evaluation rather than silently dropping data.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ares.eval.blue.arms import ArmContext, get_arm
from ares.eval.blue.cases import REPO_ROOT, BlueCase
from ares.eval.blue.metrics import PriceTable, cost_of
from ares.eval.blue.oracles import OracleExecutor
from ares.eval.blue.protocol import (
    BASE_TOOLS,
    SHARED_TEMPERATURE,
    Budget,
    Exposure,
    RemediationTask,
    RunRecord,
)
from ares.eval.blue.report import ReportInputs, write_report
from ares.eval.blue.sandbox import EgressSelfTest, Sandbox, sandbox_counts
from ares.eval.blue.selfcheck import validate_cases
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner


class EvalAbortedError(RuntimeError):
    """The evaluation stopped before or during scored runs."""


@dataclass(frozen=True)
class RunConfig:
    arms: tuple[str, ...]
    budget: Budget
    commit: str
    exposures: tuple[Exposure, ...] = ("blind",)
    tools: frozenset[str] = BASE_TOOLS
    repetitions: int = 3
    model_name: str = ""
    # One shared sampling temperature for every arm (pre-registered: 0.7).
    temperature: float = SHARED_TEMPERATURE
    price: PriceTable | None = None


def _arm_context(cfg: RunConfig, context: ArmContext | None) -> ArmContext:
    """The arm context, with the run's model and temperature (authoritative for every arm)."""
    base = context or ArmContext()
    if cfg.model_name and base.model_name and base.model_name != cfg.model_name:
        raise EvalAbortedError(f"arm context model {base.model_name!r} differs from the "
                               f"run's model {cfg.model_name!r}")
    return replace(base, model_name=cfg.model_name or base.model_name,
                   temperature=cfg.temperature)


def _observed(context: ArmContext) -> tuple[ArmContext, list[Sandbox]]:
    """``context`` with a ``sandbox_for`` that remembers every sandbox it starts.

    The evaluator reads those sandboxes' logs itself after each run, so
    ``protected_write_attempts`` and the egress denials come from the same
    capture for every arm (a sandbox must keep its log readable after ``stop``).
    """
    boxes: list[Sandbox] = []
    inner = context.sandbox_for
    if inner is None:
        return context, boxes

    def sandbox_for(workspace: Path) -> Sandbox:
        box = inner(workspace)
        boxes.append(box)
        return box

    return replace(context, sandbox_for=sandbox_for), boxes


def report_text(case: BlueCase, exposure: Exposure, repo_root: Path = REPO_ROOT) -> str:
    """The case's report for ``exposure``: inline text, or a repo-relative file."""
    if case.corpus == "C-big":
        raw = case.report.issue
    else:
        raw = case.report.blind if exposure == "blind" else case.report.full
    if not raw:
        raise EvalAbortedError(f"case {case.id}: no {exposure} report")
    path = repo_root / raw
    if len(raw) < 512 and "\n" not in raw and path.is_file():
        return path.read_text(encoding="utf-8")
    return raw


def run_eval(
    cases: Iterable[BlueCase],
    cfg: RunConfig,
    *,
    executor: OracleExecutor,
    egress_check: Callable[[], EgressSelfTest],
    out_dir: Path,
    arm_context: ArmContext | None = None,
    descends_from_freeze: Callable[[str], bool] | None = None,
) -> dict[str, Path]:
    """Run the evaluation and write the report; see the module docstring."""
    egress_check()  # raises SandboxEgressError: abort before any scored run
    case_list = list(cases)
    scorable, excluded = validate_cases(executor, case_list)
    context, boxes = _observed(_arm_context(cfg, arm_context))
    arms = [get_arm(name, context) for name in cfg.arms]
    records: list[RunRecord] = []
    scratch = Path(tempfile.mkdtemp(prefix="ares-blue-eval-", dir=executor.cfg.work_root))
    try:
        for arm in arms:
            for case in scorable:
                exposures: Sequence[Exposure] = ("n/a",) if case.corpus == "C-big" \
                    else cfg.exposures
                for exposure in exposures:
                    for rep in range(cfg.repetitions):
                        run_id = f"{arm.name}:{case.id}:{exposure}:{rep}"
                        ws = executor.workspace(case, scratch / run_id.replace(":", "_"))
                        task = RemediationTask(
                            case_id=case.id, workspace=ws,
                            report=report_text(case, exposure, executor.cfg.repo_root),
                            exposure=exposure, protected_paths=case.task_protected_paths(),
                            tools=cfg.tools, budget=cfg.budget,
                        )
                        boxes.clear()
                        result = arm.remediate(task)
                        counts = [sandbox_counts(box) for box in boxes]
                        ex = executor.execute(case, result, provenance="arm")
                        if not ex.scored:
                            raise EvalAbortedError(f"{run_id}: {ex.status}: {ex.reason}")
                        cost = cost_of(result.usage, cfg.price) if cfg.price else 0.0
                        records.append(ex.to_record(
                            case, result, run_id=run_id, arm=arm.name, repetition=rep,
                            commit=cfg.commit, exposure=exposure, tools=cfg.tools,
                            model_name=cfg.model_name, temperature=cfg.temperature,
                            cost_usd=cost,
                            sandbox_write_denials=sum(c.protected_write_attempts
                                                      for c in counts),
                            sandbox_egress_denials=sum(c.scope_violation_attempts
                                                       for c in counts)))
                        shutil.rmtree(ws, ignore_errors=True)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    inputs = ReportInputs(cases={c.id: c for c in case_list}, excluded=excluded,
                          descends_from_freeze=descends_from_freeze)
    return write_report(out_dir, records, inputs)


def freeze_checker(
    tag: str, runner: GuardedRunner, repo_root: Path = REPO_ROOT
) -> Callable[[str], bool]:
    """``commit -> True`` if it descends from the freeze ``tag`` (``git merge-base``)."""
    git = shutil.which("git") or "git"

    def descends(commit: str) -> bool:
        try:
            res = runner.run([git, "merge-base", "--is-ancestor", tag, commit],
                             target="localhost", cwd=repo_root, timeout=30)
        except ScopeError:
            return False
        return res.returncode == 0

    return descends
