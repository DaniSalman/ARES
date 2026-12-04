"""``LiveBlueEngine``: the real Blue agent behind the app's ``BlueEngine`` seam.

``ares.app.engines.BlueEngine.remediate(target, finding) -> AttackTrace`` is the
connection contract. This engine satisfies it structurally with the real
:class:`~ares.blue.agent.BlueAgent`: it wraps the finding in a minimal Red-style
``AttackTrace``, calls :meth:`BlueAgent.propose_patch`, and returns an
``AttackTrace`` whose single step records Blue's work (thought = the rationale,
action = ``propose_patch``, observation = the unified diff).

Safety properties, all structural:

- importing this module does nothing (no network, no model, no file access; the
  model backend is only built when the first patch is requested);
- the agent is exposure-``blind`` by default, so the Red trace payload never
  reaches a model;
- no sandbox is configured, so the agent's ``shell`` / ``run_tests`` tools refuse
  (nothing runs on the host); the agent reads and edits a throwaway COPY of the
  source tree, never the original, and the copy is deleted after the call;
- the target host is re-checked against the scope guard before any work;
- model spend is metered per call and a priced model is refused without a cap
  (``ARES_MAX_SPEND_USD``).

The Blue variant behind the engine is a setting, ``ARES_BLUE_ARM`` (or the ``arm``
argument): ``ares-blue-v2`` (the default: the pre-registered confirmatory winner) or
``ares-blue-single`` (the frozen dev-screen champion). Anything else is refused with a
clear error, never a silent fallback. ``baseline-harness`` is NOT offered: it runs every
shell command inside an evaluation sandbox container, which this engine deliberately does
not have (nothing runs on the host).
"""

from __future__ import annotations

import math
import os
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ares.blue.agent import AgentExposure, BlueAgent, PatchProposal, default_llm_factory
from ares.blue.config import BlueConfig, V2Config
from ares.blue.loop import LLMBackend, LLMReply, Message
from ares.eval.blue.protocol import SHARED_TEMPERATURE, Budget
from ares.eval.blue.workspace import copy_tree
from ares.findings import Finding
from ares.red.engine import AttackTrace, Objective, Step, Target
from ares.scope import ScopeGuard

# The frozen champion (configs/blue/ares-blue.yaml): ares-blue-single, raw comment policy.
CHAMPION_CONFIG = BlueConfig(arm="ares-blue-single", comment_policy="raw")
# The pre-registered dev-screen per-run budget (configs/blue/dev-screen/budget.yaml).
DEFAULT_BUDGET = Budget(max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900.0,
                        max_retest_calls=0)
# The v2 study per-run budget (configs/blue/v2-study/budget.yaml), the one ares-blue-v2 was
# measured under in the confirmatory run.
V2_STUDY_BUDGET = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800.0,
                         max_retest_calls=0)

MODEL_ENV = "ARES_MODEL_NAME"
SPEND_ENV = "ARES_MAX_SPEND_USD"
SOURCE_ENV = "ARES_BLUE_SOURCE_DIR"
ARM_ENV = "ARES_BLUE_ARM"
# The Blue variants this engine can drive, and the default (the pre-registered confirmatory
# winner). baseline-harness is deliberately absent: see the module docstring.
DEFAULT_ARM = "ares-blue-v2"
ACCEPTED_ARMS: tuple[str, ...] = ("ares-blue-v2", "ares-blue-single")


class BlueEngineConfigError(ValueError):
    """The live Blue engine is not (or wrongly) configured."""


class SpendCapReached(RuntimeError):
    """The engine's model spend reached its cap; no further model call is made."""


class _Meter:
    """Cumulative model spend/usage across every call the engine makes."""

    def __init__(self, cap_usd: float | None) -> None:
        self.cap_usd = cap_usd
        self.spent_usd = 0.0
        self.llm_calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def before_call(self) -> None:
        if self.cap_usd is not None and self.spent_usd >= self.cap_usd:
            raise SpendCapReached(
                f"model spend ${self.spent_usd:.4f} reached the cap ${self.cap_usd:.4f}")

    def record(self, reply: LLMReply) -> None:
        self.spent_usd += reply.cost_usd
        self.llm_calls += 1
        self.tokens_in += reply.tokens_in
        self.tokens_out += reply.tokens_out


class _MeteredLLM:
    """An :class:`LLMBackend` that charges every reply to a :class:`_Meter`."""

    def __init__(self, inner: LLMBackend, meter: _Meter) -> None:
        self._inner = inner
        self._meter = meter
        self.model_name = inner.model_name

    def __getattr__(self, name: str) -> object:  # e.g. max_output_tokens
        return getattr(self._inner, name)

    def complete(
        self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]],
        *, max_tokens: int | None = None, timeout: float | None = None,
    ) -> LLMReply:
        self._meter.before_call()
        reply = self._inner.complete(messages, tool_schemas, max_tokens=max_tokens,
                                     timeout=timeout)
        self._meter.record(reply)
        return reply


def config_for_arm(arm: str) -> tuple[BlueConfig | V2Config, Budget]:
    """The arm configuration and per-run budget for ``arm`` (one of :data:`ACCEPTED_ARMS`).

    Unknown names raise :class:`BlueEngineConfigError`; there is no fallback to the default.
    """
    name = arm.strip()
    if name == "ares-blue-v2":
        # the arm's own defaults are the frozen configs/blue/v2/ares-blue-v2.yaml values
        return (V2Config.model_validate({"arm": "ares-blue-v2", "comment_policy": "raw"}),
                V2_STUDY_BUDGET)
    if name == "ares-blue-single":
        return CHAMPION_CONFIG, DEFAULT_BUDGET
    hint = (" ('baseline-harness' cannot be driven here: it needs an evaluation sandbox "
            "container, which this engine deliberately does not have)"
            if name == "baseline-harness" else "")
    raise BlueEngineConfigError(
        f"unknown Blue arm {name!r} (set {ARM_ENV} to one of {', '.join(ACCEPTED_ARMS)}){hint}")


def _max_spend_from_env() -> float | None:
    raw = os.environ.get(SPEND_ENV, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise BlueEngineConfigError(f"{SPEND_ENV} is not a number: {raw!r}") from exc
    if not math.isfinite(value) or value <= 0:
        raise BlueEngineConfigError(f"{SPEND_ENV} must be a finite, positive amount: {value}")
    return value


class LiveBlueEngine:
    """The real Blue agent as a ``BlueEngine`` (``remediate`` -> ``AttackTrace``)."""

    def __init__(
        self,
        *,
        source_dir: Path | str,
        model_name: str,
        arm: str = DEFAULT_ARM,
        config: BlueConfig | V2Config | None = None,
        budget: Budget | None = None,
        exposure: AgentExposure = "blind",
        temperature: float = SHARED_TEMPERATURE,
        max_spend_usd: float | None = None,
        llm_factory: Callable[[], LLMBackend] | None = None,
        guard: ScopeGuard | None = None,
    ) -> None:
        source = Path(source_dir).expanduser().resolve()
        if not source.is_dir():
            raise BlueEngineConfigError(f"Blue source directory not found: {source}")
        if not model_name.strip():
            raise BlueEngineConfigError(f"a model name is required (set {MODEL_ENV})")
        # ``config`` (an explicit arm configuration) wins over the ``arm`` name
        arm_config, arm_budget = (config_for_arm(arm) if config is None
                                  else (config, DEFAULT_BUDGET))
        self.arm = arm_config.arm
        self.source_dir = source
        self.model_name = model_name.strip()
        self.meter = _Meter(max_spend_usd)
        self.guard = guard or ScopeGuard()
        self.last_proposal: PatchProposal | None = None
        self._workspaces: list[Path] = []
        base_factory = llm_factory or default_llm_factory(self.model_name, temperature)
        self.agent = BlueAgent(
            arm_config,
            exposure=exposure,
            workspace_for=self._fresh_workspace,
            llm_factory=lambda: _MeteredLLM(base_factory(), self.meter),
            budget=budget or arm_budget,
            model_name=self.model_name,
            temperature=temperature,
        )

    @classmethod
    def from_env(cls, **overrides: object) -> LiveBlueEngine:
        """Build from ``ARES_MODEL_NAME``, ``ARES_BLUE_SOURCE_DIR``, ``ARES_MAX_SPEND_USD``
        and the Blue variant ``ARES_BLUE_ARM`` (default :data:`DEFAULT_ARM`).

        Refuses a priced model with no spend cap (never spends without a cap) and an
        unknown arm (never falls back to the default).
        """
        kwargs: dict[str, object] = {
            "source_dir": os.environ.get(SOURCE_ENV, "").strip(),
            "model_name": os.environ.get(MODEL_ENV, "").strip(),
            "max_spend_usd": _max_spend_from_env(),
            "arm": os.environ.get(ARM_ENV, "").strip() or DEFAULT_ARM,
        }
        kwargs.update(overrides)
        if not kwargs["source_dir"]:
            raise BlueEngineConfigError(f"set {SOURCE_ENV} to the source tree Blue may patch")
        if kwargs["max_spend_usd"] is None and "llm_factory" not in kwargs:
            from ares.blue.llm_litellm import cost_usd

            if cost_usd(str(kwargs["model_name"]), 1000, 1000) > 0:
                raise BlueEngineConfigError(
                    f"{kwargs['model_name']!r} is a priced model: set {SPEND_ENV} "
                    "(refusing to spend without a cap)")
        return cls(**kwargs)  # type: ignore[arg-type]

    # ------------------------------------------------------------------ #
    def _fresh_workspace(self, component: str) -> Path:
        """A throwaway copy of the source tree for this remediation (never the original)."""
        root = Path(tempfile.mkdtemp(prefix="ares-blue-ws-"))
        self._workspaces.append(root)
        return copy_tree(self.source_dir, root / "workspace")

    def remediate(self, target: Target, finding: Finding) -> AttackTrace:
        """Patch ``finding`` on ``target``: Blue's work, as an :class:`AttackTrace`."""
        self.guard.check(target.host)  # raises ScopeError before any work
        objective = Objective(vuln_classes=(finding.vuln_class,), max_steps=1)
        seed = AttackTrace(target=target, objective=objective, steps=[], findings=[finding])
        try:
            proposal = self.agent.propose_patch(finding, seed)
        finally:
            for root in self._workspaces:
                shutil.rmtree(root, ignore_errors=True)
            self._workspaces.clear()
        self.last_proposal = proposal
        step = Step(index=1, thought=proposal.rationale, action="propose_patch",
                    observation=proposal.diff)
        return AttackTrace(target=target, objective=objective, steps=[step],
                           findings=[finding])


__all__ = [
    "ACCEPTED_ARMS",
    "ARM_ENV",
    "CHAMPION_CONFIG",
    "DEFAULT_ARM",
    "DEFAULT_BUDGET",
    "V2_STUDY_BUDGET",
    "BlueEngineConfigError",
    "LiveBlueEngine",
    "SpendCapReached",
    "config_for_arm",
]
