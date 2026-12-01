"""The ``ares eval blue`` run loop (task 6.2).

Order of operations (spec "Scope-guarded evaluation execution", "Oracle
self-validation", "Uniform arm protocol"):

1. the sandbox egress self-test; a failure aborts before any scored run;
2. oracle self-validation; failing cases are excluded and listed;
3. for every scorable case, exposure and repetition, then every arm (the arm is
   the innermost loop, M2-fix V4, so a stop leaves the arms with the same cells):
   a fresh workspace (refused if it leaks an answer), the identical
   ``RemediationTask``, the arm's ``RemediationResult``, then every oracle
   through the executor with ``provenance="arm"`` (so the executor must have a
   sandbox backend);
4. the JSONL run records and the JSON/Markdown summary (:mod:`report`).

Run ids are ``<config identity or arm>|<budget hash>:<case>:<exposure>:<rep>``
(:func:`cell_run_id`) and every record carries its ``config`` and ``budget``.
Resuming: the runs already in ``--out``'s ``runs.jsonl`` are kept and their run
ids are skipped, so a resume appends until the screen is complete; prior runs
under another config or budget for an arm, or another model or temperature, are
refused (one ``--out`` directory per configuration). A stop (spend cap, or an
:class:`EvalAbortedError`, which is re-raised after the report is written) keeps
only complete cells: a (case, exposure, repetition) with a run of every arm.

A run the executor does not score (scope refusal or an infrastructure error)
aborts the evaluation rather than silently dropping data.

Parallel runs (``ares eval blue --jobs N``) are N processes of this loop, each running only the
cells ``index % N == K`` (``RunConfig.shard``) over its own ``--out``, oracle container and
sandboxes, and all of them reserving on ONE spend ledger under its file lock
(:mod:`ares.eval.blue.shards`). Nothing in this loop is shared between threads.

Per-run evaluator rules (the same for every arm, baseline included):

- every sandbox an arm starts through ``sandbox_for`` is wrapped so the
  evaluator captures the stdout/stderr of every ``exec`` itself; those outputs
  (ENETUNREACH under ``--network none``) and the sandbox log give the egress and
  write-denial counts (:func:`ares.eval.blue.sandbox.sandbox_counts`). With a
  ``sandbox_for``, a run that never started a sandbox through it aborts the
  evaluation;
- with ``retest`` off, the task's budget has no retests;
- a run that stopped on a model error is classified by exception type and HTTP
  status (:mod:`ares.blue.errors`, recorded as ``error_kind`` and the
  ``Type:status`` label in ``stop_reason``): an INFRASTRUCTURE error (rate limit,
  network timeout, 5xx, connection) is retried up to twice (backoff 30 s, 120 s)
  on a fresh workspace, and if it still fails the evaluation aborts; a
  CONFIGURATION error (not found / unknown model, auth, permission, and any
  unrecognised error) aborts at once; only CONTENT errors (context window,
  content policy, a bad request about the content) are scored. A call that ran
  out of wall time is a ``budget`` stop, not an error;
- a test-split run must use the pre-registered shared temperature;
- the hard spend cap (``RunConfig.max_spend_usd``, the CLI's ``--max-spend-usd``
  or ``ARES_MAX_SPEND_USD``): before EVERY attempt (infra retries included), if
  the spend so far plus the worst case of one attempt (the whole token budget at
  the dearer price, :func:`worst_run_cost`) would exceed the cap, the evaluation
  stops cleanly, writes the records and report so far, and marks the report
  "stopped at spend cap". The spend so far is this invocation's attempts plus
  every attempt already in the ``--out`` directory's ``spend.jsonl`` ledger (else
  its ``runs.jsonl``), so resuming cannot reset it. Prices come from
  :mod:`ares.eval.blue.prices` (pinned ``configs/prices.yaml`` first, litellm's
  map as fallback); a cap on an unpriced model is refused. Each record carries
  ``attempts``, ``attempts_cost_usd`` and ``price_source``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ares.blue.errors import kind_from_reason
from ares.eval.blue import spend
from ares.eval.blue.arms import ArmContext, config_identity, get_arm
from ares.eval.blue.cases import REPO_ROOT, BlueCase
from ares.eval.blue.metrics import PriceTable
from ares.eval.blue.oracles import OracleExecutor
from ares.eval.blue.prices import PRICES_FILE, ResolvedPrice, resolve_price
from ares.eval.blue.protocol import (
    BASE_TOOLS,
    SHARED_TEMPERATURE,
    Budget,
    Exposure,
    ProtectedPath,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
    budget_hash,
    read_jsonl,
)
from ares.eval.blue.report import (
    RUNS_FILE,
    SPEND_LEDGER,
    ReportInputs,
    ledger_spend,
    load_llm_latencies,
    write_report,
)
from ares.eval.blue.sandbox import EgressSelfTest, Sandbox, sandbox_counts
from ares.eval.blue.selfcheck import validate_cases
from ares.eval.blue.shards import in_shard, validate_shard
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.v2_order import rotated
from ares.eval.blue.v2_runstats import RUNSTATS_FILE, RunStatsConfig, RunStatsRecorder
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner, ToolResult


class CurrentTask:
    """The task being run (the evaluator runs one at a time).

    A sandbox factory reads :meth:`protected_paths` when an arm starts a sandbox:
    an arm may start it on a copy of the workspace (the sample arm does), so the
    protected paths cannot be looked up by workspace path.
    """

    def __init__(self) -> None:
        self.task: RemediationTask | None = None

    def protected_paths(self) -> tuple[ProtectedPath, ...]:
        if self.task is None:
            raise RuntimeError("no task is running: a sandbox was requested outside a run")
        return self.task.protected_paths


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
    price: PriceTable | None = None  # explicit table; else configs/prices.yaml, else litellm
    max_spend_usd: float | None = None  # hard cap on the evaluation's model spend
    prices_file: Path | None = PRICES_FILE
    allow_unpriced: bool = False  # QA7-1: estimate an unpriced model at the dearest pin
    # N2: the GLOBAL spend ledger every invocation reads and appends (the CLI's
    # --spend-ledger / ARES_SPEND_LEDGER, default eval-out/spend.jsonl). The cap
    # applies to its total, across --out directories. None: this --out only.
    spend_ledger: Path | None = None
    # The v2 study's evaluator-side recorder (ares.eval.blue.v2_runstats): the sidecar
    # v2_runstats.jsonl and the per-run cost ceiling, for every arm alike. None (the default,
    # and every earlier study): nothing is wrapped and nothing is written.
    runstats: RunStatsConfig | None = None
    # The v2 study's interleaving (design §2.5): within each (case, exposure, repetition) cell the
    # arms run in a ROTATION of ``arms`` by the cell index (ares.eval.blue.v2_order). False (the
    # default, and every earlier study): the listed order in every cell.
    rotate_arms: bool = False
    # ``--jobs`` (ares.eval.blue.shards): this process owns only the (case, exposure, repetition)
    # cells whose global index is ``K`` modulo ``N`` (``shard=(K, N)``); every arm of an owned cell
    # runs here, so a cell is never split. None: every cell (the sequential run).
    shard: tuple[int, int] | None = None
    # N8's pre-registered confirmatory budget: the YAML whose hash every test-split run must have.
    # None (the default, and every earlier study): the dev screen's budget. The v2 confirmatory
    # study pre-registers its own loosened budget (configs/blue/v2-study/budget.yaml, pinned by
    # sha256 in the amendment) and names it here (``--confirmatory-budget``); the guard still
    # refuses any other budget.
    confirmatory_budget_file: Path | None = None


RETRY_BACKOFF_S = (30.0, 120.0)  # infrastructure model errors: retried twice


def error_kind(result: RemediationResult) -> str | None:
    """``content`` / ``infra`` / ``config`` for a run that stopped on a model error.

    The arm's own classification (``error_kind``, by exception type and status code:
    :mod:`ares.blue.errors`), else the label recorded in ``stop_reason``. An error
    that cannot be classified is a configuration error: never scored.
    """
    if result.stopped_by != "error":
        return None
    return result.error_kind or kind_from_reason(result.stop_reason) or "config"


def infra_failure(result: RemediationResult) -> bool:
    """True if the run stopped on a model error with an infrastructure cause."""
    return error_kind(result) == "infra"


def config_failure(result: RemediationResult) -> bool:
    """True if the run stopped on a configuration error (abort at once)."""
    return error_kind(result) == "config"


def run_price(cfg: RunConfig) -> ResolvedPrice:
    """How this evaluation's runs are priced (:mod:`ares.eval.blue.prices`)."""
    return resolve_price(cfg.model_name, cfg.price, cfg.prices_file,
                         allow_unpriced=cfg.allow_unpriced)


def run_cost(usage: Usage, cfg: RunConfig) -> float:
    """$ for ``usage``: explicit table, else the pinned file, else litellm, else 0."""
    return run_price(cfg).cost(usage)


# N8: the confirmatory (test-split) budget is pre-registered as the dev screen's.
DEV_SCREEN_BUDGET_FILE = REPO_ROOT / "configs" / "blue" / "dev-screen" / "budget.yaml"


def confirmatory_budget_hash(path: Path = DEV_SCREEN_BUDGET_FILE) -> str:
    """The budget hash every test-split run must have: the dev-screen budget's."""
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return budget_hash(Budget.model_validate(data)) or ""


def split_problems(cases: Sequence[BlueCase], cfg: RunConfig, bhash: str | None,
                        descends_from_freeze: Callable[[str], bool] | None) -> list[str]:
    """Why test-split cases may not run (N7, N8); empty when they may or there are none."""
    tests = sorted(c.id for c in cases if c.split == "test")
    if not tests:
        return []
    problems = []
    if cfg.temperature != SHARED_TEMPERATURE:
        problems.append(f"test-split runs must use the pre-registered shared temperature "
                        f"{SHARED_TEMPERATURE}, not {cfg.temperature}")
    if descends_from_freeze is None:
        problems.append("no --freeze-tag was given")
    elif not descends_from_freeze(cfg.commit):
        problems.append(f"commit {cfg.commit} does not descend from the freeze tag")
    file = cfg.confirmatory_budget_file or DEV_SCREEN_BUDGET_FILE
    want = confirmatory_budget_hash(file)
    if bhash != want:
        try:
            shown = file.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            shown = str(file)
        problems.append(f"budget {bhash} is not the pre-registered confirmatory budget "
                        f"{want} ({shown})")
    return [f"test-split case(s) {', '.join(tests[:5])}: {p}" for p in problems]


def worst_run_cost(cfg: RunConfig) -> float:
    """A conservative cost of one attempt: the whole token budget at the dearer rate."""
    return run_price(cfg).worst_run(cfg.budget.max_tokens)


def prior_spend(out_dir: Path) -> float:
    """Spend already recorded in ``out_dir``: the attempt ledger, else ``runs.jsonl``.

    The ledger has every attempt (failed ones and those of aborted runs included),
    so resuming in the same ``--out`` directory can never reset the cap.
    """
    spent = ledger_spend(out_dir)
    if spent is not None:
        return spent
    runs = out_dir / RUNS_FILE
    if runs.is_file():
        return sum(r.cost_usd + r.attempts_cost_usd for r in read_jsonl(runs))
    return 0.0


def global_spend(ledger: Path, out_dir: Path) -> float:
    """N2: spend so far for the cap: the global ledger's total (a pending reservation
    at its worst case, QA5-1), plus any attempt of ``out_dir``'s own ledger the global
    one does not have (an ``--out`` directory written before the global ledger
    existed, e.g. the 2026-11-24 smoke run). Invalid entries fail closed (QA5-2)."""
    return spend.spend_so_far(ledger, out_dir / SPEND_LEDGER, str(out_dir.resolve()))


def _local_ledger(out_dir: Path, entry: dict[str, Any]) -> None:
    """Append one reconciled attempt to ``out_dir``'s own ledger (flushed, fsynced)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / SPEND_LEDGER).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, allow_nan=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


class CapturingSandbox:
    """A sandbox as the evaluator hands it to an arm: every exec's output is kept.

    Under ``--network none`` the only evidence of an egress attempt is in the
    command output (ENETUNREACH), so the evaluator captures it itself, the same
    way for every arm. Other attributes (e.g. ``spec``) are the inner sandbox's.
    """

    def __init__(self, inner: Sandbox, role: str = "arm") -> None:
        self.inner = inner
        self.role = role  # "ranker": a sample-arm ranker sandbox (V9), counted apart
        self.outputs: list[str] = []

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        res = self.inner.exec(argv, timeout=timeout)
        self.outputs.append(f"{res.stdout}\n{res.stderr}")
        return res

    def log_lines(self) -> Iterable[str]:
        return self.inner.log_lines()

    def stop(self) -> None:
        self.inner.stop()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def _arm_context(cfg: RunConfig, context: ArmContext | None) -> ArmContext:
    """The arm context, with the run's model and temperature (authoritative for every arm)."""
    base = context or ArmContext()
    if cfg.model_name and base.model_name and base.model_name != cfg.model_name:
        raise EvalAbortedError(f"arm context model {base.model_name!r} differs from the "
                               f"run's model {cfg.model_name!r}")
    return replace(base, model_name=cfg.model_name or base.model_name,
                   temperature=cfg.temperature)


def _observed(context: ArmContext) -> tuple[ArmContext, list[CapturingSandbox]]:
    """``context`` with a ``sandbox_for`` that remembers and wraps every sandbox.

    The evaluator reads those sandboxes' logs and captured outputs itself after
    each run, so ``protected_write_attempts`` and the egress attempts come from
    the same capture for every arm (a sandbox must keep its log readable after
    ``stop``).
    """
    boxes: list[CapturingSandbox] = []
    inner = context.sandbox_for
    if inner is None:
        return context, boxes

    def tagged(role: str) -> Callable[[Path], Sandbox]:
        def sandbox_for(workspace: Path) -> Sandbox:
            box = CapturingSandbox(inner(workspace), role)
            boxes.append(box)
            return box
        return sandbox_for

    # V9: the sample arm's ranker gets its own, tagged factory (ArmDeps.ranker_sandbox_for)
    settings = {**context.settings, "ranker_sandbox_for": tagged("ranker")}
    return replace(context, sandbox_for=tagged("arm"), settings=settings), boxes


def _response_identities(result: RemediationResult) -> dict[str, tuple[str, ...]]:
    """``response_models`` / ``system_fingerprints`` for the run record, from the arm's
    normalized trace (empty when the arm wrote none or it cannot be read)."""
    if result.trace_path is None:
        return {}
    try:
        models, prints = NormalizedTrace.read(result.trace_path).response_identities()
    except (OSError, ValueError, KeyError, IndexError):
        return {}
    return {"response_models": models, "system_fingerprints": prints}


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


def _settings(cfg: RunConfig, context: ArmContext, cases: Sequence[BlueCase],
              executor: OracleExecutor, out_dir: Path) -> ArmContext:
    """Defaults the real ARES arms need: trace dir, retest builder, git runner."""
    settings = dict(context.settings)
    settings.setdefault("trace_dir", out_dir / "traces")
    runner = getattr(executor, "runner", None)
    if runner is not None:
        settings.setdefault("git_runner", runner)
    if "retest" in cfg.tools and "retest_for" not in settings:
        from ares.eval.blue.retest import RetestTool

        by_id = {c.id: c for c in cases}
        settings["retest_for"] = lambda task: RetestTool(executor, by_id[task.case_id],
                                                         task.budget)
    return replace(context, settings=settings)


def run_eval(
    cases: Iterable[BlueCase],
    cfg: RunConfig,
    *,
    executor: OracleExecutor,
    egress_check: Callable[[], EgressSelfTest],
    out_dir: Path,
    arm_context: ArmContext | None = None,
    descends_from_freeze: Callable[[str], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    current: CurrentTask | None = None,
) -> dict[str, Path]:
    """Run the evaluation and write the report; see the module docstring."""
    validate_shard(cfg.shard)
    case_list = list(cases)
    pre_budget = cfg.budget if "retest" in cfg.tools else \
        cfg.budget.model_copy(update={"max_retest_calls": 0})
    problems = split_problems(case_list, cfg, budget_hash(pre_budget),
                                   descends_from_freeze)
    if problems:  # N7/N8: before anything starts, self-validation included
        raise EvalAbortedError("; ".join(problems))
    egress_check()  # raises SandboxEgressError: abort before any scored run
    scorable, excluded = validate_cases(executor, case_list)
    if cfg.temperature != SHARED_TEMPERATURE and any(c.split == "test" for c in scorable):
        raise EvalAbortedError(f"test-split runs must use the pre-registered shared "
                               f"temperature {SHARED_TEMPERATURE}, not {cfg.temperature}")
    price = run_price(cfg)
    if cfg.max_spend_usd is not None and not price.priced:
        raise EvalAbortedError(
            f"a spend cap (--max-spend-usd / ARES_MAX_SPEND_USD) needs a priced model: "
            f"{cfg.model_name or '(no model)'!r} is in neither configs/prices.yaml nor "
            "litellm's price map, so every run would cost $0 and the cap would enforce "
            "nothing; add the model's prices to configs/prices.yaml")
    worst = price.worst_run(cfg.budget.max_tokens)
    # QA5-1: every attempt reserves its worst case in ONE ledger under a file lock:
    # the global ledger (N2), else this --out directory's. Read once up front so an
    # invalid ledger refuses before anything runs (QA5-2: fail closed).
    reserve_ledger = cfg.spend_ledger if cfg.spend_ledger is not None \
        else out_dir / SPEND_LEDGER
    local_ledger = out_dir / SPEND_LEDGER if cfg.spend_ledger is not None else None
    out_key = str(out_dir.resolve())
    spend.spend_so_far(reserve_ledger, local_ledger, out_key)
    context = _settings(cfg, _arm_context(cfg, arm_context), scorable, executor, out_dir)
    context, boxes = _observed(context)
    recorder = RunStatsRecorder(cfg.runstats, price.cost, out_dir / RUNSTATS_FILE) \
        if cfg.runstats is not None else None
    if recorder is not None:
        context = recorder.instrument(context)
    arms = [get_arm(name, context) for name in cfg.arms]
    budget = cfg.budget if "retest" in cfg.tools else \
        cfg.budget.model_copy(update={"max_retest_calls": 0})
    bhash = budget_hash(budget)
    identities = {arm.name: config_identity(arm.name, context.settings) for arm in arms}
    prior = _prior_records(out_dir, cfg, context.model_name,
                           {a: (a, identities[a] or "", bhash or "") for a in identities})
    done = {r.run_id for r in prior}
    records: list[RunRecord] = []
    spent: list[float] = []  # every attempt's cost, failed attempts included
    stopped: str | None = None
    aborted: EvalAbortedError | None = None
    crash: BaseException | None = None
    scratch = Path(tempfile.mkdtemp(prefix="ares-blue-eval-", dir=executor.cfg.work_root))
    last_stats: list[dict[str, Any]] = []  # the v2 sidecar row of the latest attempt

    def attempt(arm: Any, case: BlueCase, exposure: Exposure, ws: Path) -> RemediationResult:
        task = RemediationTask(
            case_id=case.opaque_id or case.id, workspace=ws,  # arms never see the name
            report=report_text(case, exposure, executor.cfg.repo_root),
            exposure=exposure, protected_paths=case.task_protected_paths(),
            tools=cfg.tools, budget=budget,
        )
        boxes.clear()
        if current is not None:
            current.task = task
        try:
            if recorder is not None:
                with recorder.measure() as meter:
                    result: RemediationResult = arm.remediate(task)
                last_stats[:] = [recorder.finish(meter, result, task.budget)]
            else:
                result = arm.remediate(task)
        finally:
            if current is not None:
                current.task = None
        spent.append(run_cost(result.usage, cfg))
        return result

    def one_run(arm: Any, case: BlueCase, exposure: Exposure, rep: int, run_id: str) -> None:
        dest = scratch / _SAFE.sub("_", run_id)
        costs: list[float] = []  # this run's attempts
        for retry in range(len(RETRY_BACKOFF_S) + 1):
            # QA3-2/V3: the hard cap is checked before EVERY attempt (retries
            # included) against the worst case of one attempt.
            nonlocal stopped
            rid = spend.reserve(reserve_ledger, worst=worst, cap=cfg.max_spend_usd,
                                out=out_key, run_id=run_id, attempt=retry + 1,
                                price_source=price.source, local=local_ledger)
            if rid is None:
                total = spend.spend_so_far(reserve_ledger, local_ledger, out_key)
                stopped = (f"stopped at spend cap: ${total:.4f} spent or reserved, next "
                           f"attempt estimated at worst ${worst:.4f}, cap "
                           f"${cfg.max_spend_usd:.4f} (before {run_id}, attempt {retry + 1})")
                raise _SpendCapReached
            entry = {"run_id": run_id, "attempt": retry + 1, "price_source": price.source}
            try:
                # N9: a fresh oracle container for every attempt (retests and scoring
                # of this attempt share it); nothing an earlier run started survives.
                executor.prepare(case)
                ws = executor.workspace(case, dest / f"try{retry}")
                result = attempt(arm, case, exposure, ws)
            except BaseException as exc:
                # QA5-3: an attempt that raises may have paid for model calls: it stays
                # charged at its reserved worst case. QA6 nit: a failure to record that
                # must not mask the attempt's own exception; the line then simply stays
                # ``reserved`` (still charged at the worst case, fail-safe).
                try:
                    charged = spend.settle(reserve_ledger, rid, cost=None, stopped_by=None)
                    if local_ledger is not None:
                        _local_ledger(out_dir, {**entry, "cost_usd": charged,
                                                "stopped_by": "exception",
                                                "status": spend.CHARGED_ON_ERROR})
                except Exception as settle_exc:  # noqa: BLE001 - reported on exc, re-raised below
                    exc.add_note(f"spend ledger: could not mark reservation {rid} "
                                 f"charged_on_error ({type(settle_exc).__name__}: "
                                 f"{settle_exc}); it stays reserved at its worst case")
                raise
            costs.append(spent[-1])
            spend.settle(reserve_ledger, rid, cost=spent[-1], stopped_by=result.stopped_by)
            if local_ledger is not None:
                _local_ledger(out_dir, {**entry, "cost_usd": spent[-1],
                                        "stopped_by": result.stopped_by,
                                        "status": spend.SETTLED})
            if config_failure(result):
                raise EvalAbortedError(
                    f"{run_id}: configuration error ({result.stop_reason}): check the "
                    "model name, credentials and provider settings; aborting rather than "
                    "scoring a failed fix")
            if not infra_failure(result):
                break
            shutil.rmtree(ws, ignore_errors=True)
            if retry == len(RETRY_BACKOFF_S):
                raise EvalAbortedError(
                    f"{run_id}: the model call kept failing ({result.stop_reason}) after "
                    f"{retry} retries; aborting rather than scoring a failed fix")
            sleep(RETRY_BACKOFF_S[retry])
        if context.sandbox_for is not None and not boxes:
            raise EvalAbortedError(
                f"{run_id}: the arm never started a sandbox through sandbox_for, so its "
                "shell was not confined or observed")
        counts = [sandbox_counts(box.inner, box.outputs) for box in boxes
                  if box.role != "ranker"]
        ranker = [sandbox_counts(box.inner, box.outputs) for box in boxes
                  if box.role == "ranker"]
        ex = executor.execute(case, result, provenance="arm")
        if not ex.scored:
            raise EvalAbortedError(f"{run_id}: {ex.status}: {ex.reason}")
        records.append(ex.to_record(
            case, result, run_id=run_id, arm=arm.name, repetition=rep, commit=cfg.commit,
            exposure=exposure, tools=cfg.tools, model_name=context.model_name,
            temperature=cfg.temperature, cost_usd=costs[-1], config=identities[arm.name],
            sandbox_write_denials=sum(c.protected_write_attempts for c in counts),
            sandbox_egress_denials=sum(c.scope_violation_attempts for c in counts),
        ).model_copy(update={
            **_response_identities(result),
            "attempts": len(costs), "attempts_cost_usd": sum(costs[:-1]),
            "price_source": price.source, "budget": budget,
            "ranker_sandbox_write_denials": sum(c.protected_write_attempts for c in ranker),
            "ranker_sandbox_egress_denials": sum(c.scope_violation_attempts for c in ranker)}))
        _append_record(out_dir, records[-1])  # N10: on disk the moment it is scored
        if recorder is not None and last_stats:
            recorder.append(run_id, arm.name, last_stats[0])
        shutil.rmtree(dest, ignore_errors=True)

    try:
        # V4: arm innermost, so a stop leaves every arm with the same cells.
        cell = 0  # the cell index the v2 rotation uses (case, exposure, repetition order)
        for case in scorable:
            exposures: Sequence[Exposure] = ("n/a",) if case.corpus == "C-big" \
                else cfg.exposures
            for exposure in exposures:
                for rep in range(cfg.repetitions):
                    order = rotated(arms, cell) if cfg.rotate_arms else arms
                    owned = in_shard(cell, cfg.shard)  # the index is global: a rotation is too
                    cell += 1
                    for arm in order if owned else ():
                        run_id = cell_run_id(identities[arm.name] or arm.name, bhash,
                                             case.id, exposure, rep)
                        if run_id not in done:  # resume: a run already in --out
                            one_run(arm, case, exposure, rep, run_id)
    except _SpendCapReached:
        pass
    except EvalAbortedError as exc:
        aborted = exc
        stopped = f"aborted: {exc}"
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - N10: any crash aborts
        # An unexpected error (an arm bug, Ctrl-C) takes the abort path too: the
        # report is written with every run scored so far, then the error is re-raised.
        crash = exc
        stopped = f"aborted: unexpected {type(exc).__name__}: {exc}"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if stopped is not None:
        # Keep only complete cells (every arm ran) among THIS invocation's runs (N11):
        # a prior run is paid for and is never deleted, even if its cell is incomplete.
        complete = {r.run_id for r in complete_cells(prior + records, list(identities))}
        new = [r for r in records if r.run_id in complete]
        dropped = len(records) - len(new)
        if dropped:
            stopped += (f"; {dropped} run(s) of this invocation's incomplete cells dropped "
                        "(a resume in this --out directory re-runs them)")
        records = prior + new
    else:
        records = prior + records
    inputs = ReportInputs(cases={c.id: c for c in case_list}, excluded=excluded,
                          descends_from_freeze=descends_from_freeze, stopped=stopped,
                          llm_latencies_s=load_llm_latencies(records, out_dir),
                          spend_usd=global_spend(cfg.spend_ledger, out_dir)
                          if cfg.spend_ledger is not None else prior_spend(out_dir),
                          spend_cap_usd=cfg.max_spend_usd, spend_ledger=cfg.spend_ledger)
    paths = write_report(out_dir, records, inputs)
    if crash is not None:
        raise crash
    if aborted is not None:
        raise aborted
    return paths


_SAFE = re.compile(r"[^A-Za-z0-9._-]")


def cell_run_id(identity: str, bhash: str | None, case_id: str, exposure: str,
                rep: int) -> str:
    """``<config identity or arm>|<budget hash>:<case>:<exposure>:<rep>`` (V4)."""
    return f"{identity}|{bhash or 'nobudget'}:{case_id}:{exposure}:{rep}"


def _append_record(out_dir: Path, record: RunRecord) -> None:
    """N10: append one scored record to ``runs.jsonl`` at once, flushed and fsynced,
    so a crash later in the evaluation never loses a paid run (the final report
    rewrites the file with the kept set)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / RUNS_FILE).open("a", encoding="utf-8") as fh:
        fh.write(record.model_dump_json() + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def complete_cells(records: Sequence[RunRecord], arms: Sequence[str]) -> list[RunRecord]:
    """The records whose (case, exposure, repetition) cell has a run of every arm."""
    by_cell: dict[tuple[str, str, int], set[str]] = {}
    for r in records:
        by_cell.setdefault((r.case_id, r.exposure, r.repetition), set()).add(r.arm)
    need = set(arms)
    return [r for r in records if need <= by_cell[(r.case_id, r.exposure, r.repetition)]]


def _prior_records(out_dir: Path, cfg: RunConfig, model_name: str,
                   planned: dict[str, tuple[str, str, str]]) -> list[RunRecord]:
    """Runs already in ``out_dir`` (resume, V4), refused if they would not pool with
    this invocation's: another config or budget for an arm, model or temperature."""
    path = out_dir / RUNS_FILE
    if not path.is_file():
        return []
    prior = list(read_jsonl(path))
    for r in prior:
        want = planned.get(r.arm)
        if want is not None and r.config_key != want:
            raise EvalAbortedError(
                f"{out_dir} already holds {r.arm} runs under config {r.config or '(none)'} "
                f"budget {r.budget_hash or '(unrecorded)'}; this invocation uses config "
                f"{want[1] or '(none)'} budget {want[2]}. Use a fresh --out directory per "
                "configuration")
        if r.model_name != model_name or r.temperature != cfg.temperature:
            raise EvalAbortedError(
                f"{out_dir} already holds runs at model {r.model_name!r}, temperature "
                f"{r.temperature}; this invocation uses {model_name!r} at "
                f"{cfg.temperature}. Use a fresh --out directory")
    return prior


class _SpendCapReached(Exception):
    pass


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
