"""The evaluator-side recorder of the v2 study (design §2.5, §2.6; task 4.2).

Applied by the evaluator to EVERY arm alike, additive, with no change to ``RunRecord`` or
``RemediationResult``. Per run it keeps, in the sidecar ``v2_runstats.jsonl`` next to the run
log (keyed by run id):

- ``model_s`` (time inside model calls), ``tool_s`` (time inside sandbox execution) and
  ``other_s`` (the rest of the wall time, the graph build included), so API latency does not
  pass for arm slowness; model calls, tokens and the cost under the pinned price;
- the limit kind that ended the run (``time`` / ``calls`` / ``tokens`` / ``cost``), derived from
  usage against the study budget by :func:`ares.eval.blue.v2_limits.derive_limit_kind`, and any
  disagreement with the arm's own ``budget_exhausted``;
- the cost-ceiling watch: a cumulative cost over the recorded usage at the pinned price, checked
  BEFORE each model call like the other budget dimensions. Route: a cost-metering wrapper on the
  model client. ARES arms get it through ``settings["llm_factory"]``; ``baseline-harness`` gets it
  through its documented ``settings["baseline_completion"]`` injection point, wrapping
  ``litellm.completion`` called with the same arguments as mini-swe-agent's own ``_query`` (which
  only appends a hint to an ``AuthenticationError`` message that is never recorded), so the
  pinned baseline module is not modified. A ceiling hit raises :class:`CostCeilingReached`; the
  loops end the run on it as a model-call error of the content kind (scored on the held diff,
  never retried: :mod:`ares.blue.errors`) and the sidecar says ``limit_kind: cost``.

The wrappers never see a prompt's content beyond passing it through, never alter a reply and
never read oracle, ``retest`` or case information.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ares.blue.loop import LLMBackend, LLMReply, Message
from ares.eval.blue.arms import ArmContext
from ares.eval.blue.protocol import Budget, RemediationResult, Usage
from ares.eval.blue.sandbox import Sandbox
from ares.eval.blue.v2_limits import derive_limit_kind, limit_fractions, overshoot_s
from ares.tooling.runner import ToolResult

RUNSTATS_FILE = "v2_runstats.jsonl"
# An arm-flagged stop with no dimension at its limit agrees with usage when the nearest one is
# at least this close (the loop can stop just short of a token cap: the next prompt would not
# fit); anything lower is listed as a disagreement.
NEAR_LIMIT = 0.8


class CostCeilingReached(RuntimeError):  # noqa: N818 - a limit stop, named for what it is
    """The run's cumulative cost reached the per-run ceiling; the next model call is refused."""


@dataclass(frozen=True)
class RunStatsConfig:
    """What the evaluator needs to record the v2 sidecar and watch the cost ceiling."""

    max_cost_usd: float | None = None  # the per-run ceiling (configs/blue/v2-study/ceilings.yaml)


def load_runstats_config(path: Path) -> RunStatsConfig:
    """``configs/blue/v2-study/ceilings.yaml`` as a :class:`RunStatsConfig` (the CLI's
    ``--runstats``): one key, ``max_cost_usd``, a positive number. Anything else is refused."""
    import math

    import yaml

    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"invalid ceilings file {path}: {exc}") from exc
    if not isinstance(data, dict) or set(data) != {"max_cost_usd"}:
        raise ValueError(f"invalid ceilings file {path}: expected exactly one key, max_cost_usd")
    cost = data["max_cost_usd"]
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) \
            or cost <= 0:
        raise ValueError(f"invalid ceilings file {path}: max_cost_usd must be a positive number")
    return RunStatsConfig(max_cost_usd=float(cost))


@dataclass
class RunMeter:
    """One run's measurements (filled by the wrappers while the arm runs)."""

    started: float
    model_s: float = 0.0
    tool_s: float = 0.0
    model_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    cost_usd: float = 0.0
    cost_ceiling_hit: bool = False


class RunStatsRecorder:
    """Instruments an :class:`ArmContext` and turns each run into a sidecar row."""

    def __init__(self, cfg: RunStatsConfig, cost: Callable[[Usage], float], sidecar: Path,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.cfg, self._cost, self.sidecar, self.clock = cfg, cost, sidecar, clock
        self.current: RunMeter | None = None

    @property
    def ceiling(self) -> float | None:
        return self.cfg.max_cost_usd

    # -- wiring ----------------------------------------------------------------------

    def instrument(self, context: ArmContext) -> ArmContext:
        """``context`` with metered model clients and timed sandboxes for every arm."""
        settings = dict(context.settings)
        inner_factory = settings.get("llm_factory")

        def llm_factory(model: str, temperature: float) -> LLMBackend:
            if inner_factory is not None:
                backend: LLMBackend = inner_factory(model, temperature)
            else:
                from ares.blue.llm_litellm import ChatLiteLLMBackend

                backend = ChatLiteLLMBackend(model, temperature)
            return MeteredLLM(backend, self)

        settings["llm_factory"] = llm_factory
        settings["baseline_completion"] = self.completion_wrapper(
            settings.get("baseline_completion"))

        def timed(factory: Callable[[Path], Sandbox] | None) -> Callable[[Path], Sandbox] | None:
            if factory is None:
                return None
            return lambda workspace: TimedSandbox(factory(workspace), self)  # type: ignore[return-value]

        sandbox_for = timed(context.sandbox_for)
        if settings.get("ranker_sandbox_for") is not None:
            settings["ranker_sandbox_for"] = timed(settings["ranker_sandbox_for"])
        return replace(context, sandbox_for=sandbox_for, settings=settings)

    def completion_wrapper(self, inner: Callable[..., Any] | None) -> Callable[..., Any]:
        """A ``litellm.completion``-shaped function with the cost watch and the model clock."""

        def completion(*args: Any, **kwargs: Any) -> Any:
            fn = inner
            if fn is None:
                import litellm

                fn = litellm.completion
            self._before_call()
            start = self.clock()
            try:
                response = fn(*args, **kwargs)
            finally:
                self._after_call(self.clock() - start)
            from ares.eval.blue.arms.baseline import usage_of

            self._charge(usage_of(response))
            return response

        return completion

    # -- per run ---------------------------------------------------------------------

    @contextmanager
    def measure(self) -> Iterator[RunMeter]:
        """Meter one ``arm.remediate`` call."""
        run = RunMeter(started=self.clock())
        self.current = run
        try:
            yield run
        finally:
            self.current = None

    def finish(self, run: RunMeter, result: RemediationResult, budget: Budget) -> dict[str, Any]:
        """The sidecar row of a finished run (see the module docstring)."""
        wall = max(0.0, self.clock() - run.started)
        usage = result.usage
        metered = run.model_calls > 0 or usage.llm_calls == 0
        flagged = bool(result.budget_exhausted)
        kind = derive_limit_kind(
            usage, budget, submitted=result.stopped_by == "submit", flagged=flagged,
            cost_usd=run.cost_usd, max_cost_usd=self.ceiling,
            cost_ceiling_hit=run.cost_ceiling_hit)
        disagreement = ""
        reached = derive_limit_kind(usage, budget, submitted=result.stopped_by == "submit",
                                    flagged=False, cost_usd=run.cost_usd,
                                    max_cost_usd=self.ceiling)
        if kind != "cost":
            nearest = max(limit_fractions(usage, budget).values())
            if flagged and reached is None and nearest < NEAR_LIMIT:
                disagreement = "arm flagged a budget stop, usage is within every limit"
            elif reached is not None and not flagged:
                disagreement = f"usage reached the {reached} limit, the arm did not flag a stop"
        other = max(0.0, wall - run.model_s - run.tool_s) if metered else None
        return {
            "wall_s": round(wall, 3), "arm_wall_s": round(usage.wall_s, 3),
            "model_s": round(run.model_s, 3) if metered else None,
            "tool_s": round(run.tool_s, 3) if metered else None,
            "other_s": round(other, 3) if other is not None else None,
            "model_calls": run.model_calls, "tool_calls": usage.tool_calls,
            "tokens_in": run.tokens_in, "tokens_out": run.tokens_out,
            "tokens_cached": run.tokens_cached, "cost_usd": round(run.cost_usd, 6),
            "limit_kind": kind, "cost_ceiling_hit": run.cost_ceiling_hit,
            "arm_flagged_budget": flagged, "disagreement": disagreement,
            "wall_overshoot_s": round(overshoot_s(usage, budget), 3),
            "stopped_by": result.stopped_by,
        }

    def append(self, run_id: str, arm: str, stats: Mapping[str, Any]) -> None:
        """Append one row to the sidecar (flushed and fsynced, like the run log)."""
        self.sidecar.parent.mkdir(parents=True, exist_ok=True)
        row = {"run_id": run_id, "arm": arm, **stats}
        with self.sidecar.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    # -- the wrappers' callbacks -----------------------------------------------------

    def _before_call(self) -> None:
        run = self.current
        if run is None:
            return
        if self.ceiling is not None and run.cost_usd >= self.ceiling:
            run.cost_ceiling_hit = True
            raise CostCeilingReached(
                f"the per-run cost ceiling ({self.ceiling:g} USD) is reached")

    def _after_call(self, seconds: float) -> None:
        if self.current is not None:
            self.current.model_s += max(0.0, seconds)
            self.current.model_calls += 1

    def _charge(self, usage: Mapping[str, int]) -> None:
        run = self.current
        if run is None:
            return
        run.tokens_in += int(usage.get("tokens_in", 0))
        run.tokens_out += int(usage.get("tokens_out", 0))
        run.tokens_cached += int(usage.get("tokens_cached", 0))
        run.cost_usd += self._cost(Usage(
            tokens_in=int(usage.get("tokens_in", 0)), tokens_out=int(usage.get("tokens_out", 0)),
            tokens_cached=int(usage.get("tokens_cached", 0))))


class MeteredLLM:
    """A model client with the cost watch and the model clock in front of it."""

    def __init__(self, inner: LLMBackend, recorder: RunStatsRecorder) -> None:
        self._inner = inner
        self._rec = recorder
        self.model_name = inner.model_name

    def complete(self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]],
                 *, max_tokens: int | None = None, timeout: float | None = None) -> LLMReply:
        rec = self._rec
        rec._before_call()
        start = rec.clock()
        try:
            reply = self._inner.complete(messages, tool_schemas, max_tokens=max_tokens,
                                         timeout=timeout)
        finally:
            rec._after_call(rec.clock() - start)
        rec._charge({"tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out,
                     "tokens_cached": reply.tokens_cached})
        return reply

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._inner, name)  # max_output_tokens, calls (test fakes), ...


class TimedSandbox:
    """A sandbox that adds its exec time to the run's ``tool_s``; everything else is the
    inner sandbox's (``spec``, ``log_lines``, ``stop``, ``reap``)."""

    def __init__(self, inner: Sandbox, recorder: RunStatsRecorder) -> None:
        self._inner = inner
        self._rec = recorder

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        start = self._rec.clock()
        try:
            return self._inner.exec(argv, timeout=timeout)
        finally:
            run = self._rec.current
            if run is not None:
                run.tool_s += max(0.0, self._rec.clock() - start)

    def log_lines(self) -> Iterable[str]:
        return self._inner.log_lines()

    def stop(self) -> None:
        self._inner.stop()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._inner, name)


# --------------------------------------------------------------------------- #
# Reading the sidecar
# --------------------------------------------------------------------------- #


def read_sidecar(path: Path) -> dict[str, dict[str, Any]]:
    """The sidecar rows by run id (the last row of a run id wins)."""
    out: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            out[str(row["run_id"])] = row
    return out


def disagreements(rows: Iterable[Mapping[str, Any]]) -> list[tuple[str, str, str]]:
    """``(run id, arm, text)`` of every run whose derived limit disagrees with the arm's own
    ``budget_exhausted`` (the analysis lists them)."""
    return [(str(r["run_id"]), str(r["arm"]), str(r["disagreement"]))
            for r in rows if r.get("disagreement")]


@dataclass
class LimitShares:
    """Per arm: runs, and how many ended on each limit kind (for the report)."""

    runs: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)


def limit_shares(rows: Iterable[Mapping[str, Any]]) -> dict[str, LimitShares]:
    out: dict[str, LimitShares] = {}
    for r in rows:
        s = out.setdefault(str(r["arm"]), LimitShares())
        s.runs += 1
        if r.get("limit_kind"):
            s.by_kind[str(r["limit_kind"])] = s.by_kind.get(str(r["limit_kind"]), 0) + 1
    return out
