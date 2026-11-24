"""The Blue arm configuration, loaded from ``configs/blue/*.yaml`` (task 3.3).

Spec "Pre-declared champion selection": a configuration is an arm plus a
``comment_policy`` (and the arm's own knobs). The dev screen uses
``configs/blue/dev-screen/*.yaml``; the frozen champion is written to
``configs/blue/ares-blue.yaml`` by task 6.3, before the eval freeze tag.

The model and the sampling temperature are NOT part of this configuration: the
evaluator gives every arm in a comparison the same model and temperature through
``ArmContext`` (spec "Uniform arm protocol"), so a config file that sets either
is rejected. Optional tools (``retest``, ``code_graph``) are not part of it
either: they are toggled per experimental condition through
``RemediationTask.tools``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ares.blue.loop import Allowance
from ares.blue.tools.base import CommentPolicy
from ares.eval.blue.protocol import Budget

ArmName = Literal["ares-blue-single", "ares-blue-phased", "ares-blue-sweep", "ares-blue-sample"]
ARM_NAMES: tuple[str, ...] = ArmName.__args__  # type: ignore[attr-defined]


class RankerReserve(BaseModel):
    """What ``ares-blue-sample`` sets aside for its ranker before splitting the rest.

    Budget-shaped, sized from what the ranker does (design §4.4): once, build and
    run the suite on the pristine workspace (``fixed_*``); then for each of the N
    candidates, build, run the suite, ``retest`` and run the candidate's own test
    on the candidate and on the pristine build (``*_per_candidate``). The ranker
    is deterministic, so it needs no model tokens. :meth:`allowance` clamps each
    dimension to the case budget.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    max_tokens: int = Field(default=0, ge=0)
    # QA3-3, sized against the dev-screen budget (40 tool calls, 900 s, no retest):
    # one pristine suite run, then per candidate a build, a suite run and one own
    # test call (about N x 3 = 10 for N = 3, so each sample keeps about 10 calls),
    # plus one retest per candidate only when the retest tool is on. A candidate
    # set with more own tests than that runs out of reserve and the ranker drops
    # the own-tests signal for every candidate (design §4.4).
    fixed_tool_calls: int = Field(default=1, ge=0)  # pristine suite
    tool_calls_per_candidate: int = Field(default=3, ge=2)  # build, suite, own test
    retest_tool_calls_per_candidate: int = Field(default=1, ge=0)  # only with retest on
    fixed_wall_s: float = Field(default=30.0, ge=0.0)
    wall_s_per_candidate: float = Field(default=50.0, ge=0.0)
    max_wall_fraction: float = Field(default=0.2, gt=0.0, le=1.0)  # of the case wall time
    retest_calls_per_candidate: int = Field(default=1, ge=1)

    def allowance(self, budget: Budget, n: int) -> Allowance:
        """The reserve for ``n`` candidates, clamped to ``budget``.

        Retests: with ``R = budget.max_retest_calls`` >= 1 the ranker gets at least
        one, and at most ``R - n`` so each sample can still get one; if ``R < n + 1``
        that is impossible and :meth:`BudgetMeter.split` refuses it. With the
        retest tool off (``R = 0``) the reserve has no retest calls and no retest
        tool calls. The wall-time reserve is at most ``max_wall_fraction`` of the
        case's wall time.
        """
        r = budget.max_retest_calls
        retests = 0 if r == 0 else max(1, min(n * self.retest_calls_per_candidate, r - n))
        per_candidate = self.tool_calls_per_candidate + (
            self.retest_tool_calls_per_candidate if r > 0 else 0)
        return Allowance(
            max_tokens=min(self.max_tokens, budget.max_tokens),
            max_tool_calls=min(self.fixed_tool_calls + n * per_candidate,
                               budget.max_tool_calls),
            max_wall_s=min(self.fixed_wall_s + n * self.wall_s_per_candidate,
                           self.max_wall_fraction * budget.max_wall_s, budget.max_wall_s),
            max_retest_calls=retests)


class BlueConfig(BaseModel):
    """One ARES Blue configuration (arm, comment policy, model, arm knobs)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    arm: ArmName
    comment_policy: CommentPolicy = "raw"
    sample_n: int = Field(3, ge=1)  # ares-blue-sample: number of samples
    # ares-blue-sample: set aside for the ranker (BudgetMeter.split gives the rest 1/N each)
    ranker_reserve: RankerReserve = RankerReserve()  # frozen, so sharing it is safe
    max_loopbacks: int = Field(2, ge=0, le=2)  # phased / sweep: Verify -> Patch (spec: <= 2)


class ConfigError(ValueError):
    """A Blue configuration file is missing, malformed or invalid."""


def load_config(path: str | Path) -> BlueConfig:
    """Load and validate one ``configs/blue/*.yaml`` file."""
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"{p}: cannot read Blue config: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: a Blue config must be a YAML mapping")
    try:
        return BlueConfig.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"{p}: invalid Blue config: {exc}") from exc
