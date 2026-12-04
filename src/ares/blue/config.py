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
from pydantic import BaseModel, ConfigDict, Field, model_validator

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


def load_config(path: str | Path) -> BlueConfig | V2Config:
    """Load and validate one ``configs/blue/*.yaml`` file.

    A file whose ``arm`` is a v2 arm (``ares-blue-v2``, ``ares-blue-v2-sweep``) is read as a
    :class:`V2Config` (so ``--blue-config`` can point at ``configs/blue/v2/``); every other
    file is a :class:`BlueConfig`, exactly as before.
    """
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"{p}: cannot read Blue config: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: a Blue config must be a YAML mapping")
    if data.get("arm") in V2_ARM_NAMES:
        return load_v2_config(p)
    if data.get("arm") in V21_ARM_NAMES:
        return load_v21_config(p)
    if data.get("arm") in V22_ARM_NAMES:
        return load_v22_config(p)
    try:
        return BlueConfig.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"{p}: invalid Blue config: {exc}") from exc


# --------------------------------------------------------------------------- #
# v2 arms (openspec add-blue-v2-budget-efficiency, task 1.1). Additive: BlueConfig
# and ArmName above are untouched, so the frozen arms' configuration cannot change.
# --------------------------------------------------------------------------- #

V2ArmName = Literal["ares-blue-v2", "ares-blue-v2-sweep"]
V2_ARM_NAMES: tuple[str, ...] = V2ArmName.__args__  # type: ignore[attr-defined]
GraphExtractor = Literal["auto", "regex"]
# Keys a v2 configuration must NOT carry: the model and temperature come from the evaluator
# (ArmContext), and the budget is the study's own file (configs/blue/v2-study/); the v2
# arms show the model no limit, reserve or budget line at all.
V2_FORBIDDEN_KEYS: tuple[str, ...] = (
    "model", "model_name", "temperature", "budget", "reserve", "max_tokens",
    "max_tool_calls", "max_wall_s", "max_retest_calls", "max_cost_usd", "ceilings",
    "ranker_reserve", "sample_n", "max_loopbacks")


class V2Config(BaseModel):
    """One v2 arm configuration (``configs/blue/v2/*.yaml``): a name, a comment policy and
    the mechanism switches and knobs of design §3. No model, temperature or budget."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    arm: V2ArmName
    comment_policy: CommentPolicy = "raw"
    guard: bool = True  # fail-fast guard and no-op edit rejection
    graph: bool = True  # build the semantic graph and offer graph_query
    graph_extractor: GraphExtractor = "auto"  # tree-sitter when installed, else regex
    repo_map: bool = True  # pre-seed the repo map (round-2 tuning: on; else a route table)
    read_many_max_items: int = Field(8, ge=1, le=8)
    sweep_query_cap: int = Field(4, ge=1, le=20)  # ares-blue-v2-sweep only
    family_threshold: int = Field(2, ge=2, le=5)  # identical environment errors that close a family
    # round-2 tuning (2026-11-30): older tool observations are compacted in what the model is
    # shown (the conversation itself stays whole); the last `compaction_keep_full` stay full.
    # Round 3 (2026-11-30): OFF. Compaction cut the stubs the agent then read again (see
    # labs/blue/V2_DEV_LOG.md, T3.2); the mechanism stays behind this switch, unchanged.
    compaction: bool = False
    compaction_keep_full: int = Field(4, ge=1, le=12)
    # round-2 tuning: the finish step in front of ``submit`` (new test files stripped, skip
    # markers refused: tamper); see ares.blue.tools.finish_v2
    finish_step: bool = True
    # (round 3: the round-2 `variant_probes` rule is gone, Blue never attacks; a config that still
    # sets it is refused as an unknown key)
    # round-2 tuning, item 5: read and read_many are refused (twice at most) until one
    # graph_query has run; open from the start when no graph_query is offered
    graph_first: bool = True
    # round 3: after this many consecutive tool calls with no edit and no phase exit, ONE short
    # observation is appended to a result asking for a hypothesis and an edit (never a refusal,
    # at most MAX_NUDGES per run; 0: off); see ares.blue.tools.progress_nudge
    no_progress_nudge: int = Field(30, ge=0, le=200)

    @model_validator(mode="before")
    @classmethod
    def _no_model_or_budget(cls, data: object) -> object:
        if isinstance(data, dict):
            bad = sorted(k for k in data if k in V2_FORBIDDEN_KEYS)
            if bad:
                raise ValueError(
                    f"{', '.join(bad)}: not allowed in a v2 configuration (the model and "
                    "temperature come from the evaluator; the budget is the study's own "
                    "file; v2 arms have no budget, reserve or limit setting)")
        return data


def load_v2_config(path: str | Path) -> V2Config:
    """Load and validate one ``configs/blue/v2/*.yaml`` file."""
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"{p}: cannot read v2 config: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: a v2 config must be a YAML mapping")
    try:
        return V2Config.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"{p}: invalid v2 config: {exc}") from exc


# --------------------------------------------------------------------------- #
# v2.1 arms (Blue v2.1, 2026-11-30): the v2 arms plus the general fixes of the round-3 diagnosis
# (see labs/blue/V2_DEV_LOG.md, "v2.1 changes"). New arm names and a config class of their own, so
# the round-3 ``ares-blue-v2`` / ``ares-blue-v2-sweep`` (their configs, their identity hashes, their
# behaviour) stay exactly as they were.
# --------------------------------------------------------------------------- #

V21ArmName = Literal["ares-blue-v21", "ares-blue-v21-sweep"]
V21_ARM_NAMES: tuple[str, ...] = V21ArmName.__args__  # type: ignore[attr-defined]


class V21Config(V2Config):
    """One v2.1 arm configuration (``configs/blue/v21/*.yaml``): everything a v2 config has, and
    the switch of the one extractor change (the prompt, workflow and tool changes are the arm's)."""

    arm: V21ArmName  # type: ignore[assignment]
    # F2: read routes off hand-rolled dispatch (a branch on the request path or method in code)
    dispatch_routes: bool = True


def load_v21_config(path: str | Path) -> V21Config:
    """Load and validate one ``configs/blue/v21/*.yaml`` file."""
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"{p}: cannot read v2.1 config: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: a v2.1 config must be a YAML mapping")
    try:
        return V21Config.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"{p}: invalid v2.1 config: {exc}") from exc


# --------------------------------------------------------------------------- #
# v2.2 arms (Blue v2.2, 2026-12-04): the round-3 v2 arms plus four general fixes of a paid-run
# diagnosis (the role text, the narrowed same-flaw sweep, one lexical search before the graph-first
# gate, a root-cause nudge). A subclass of V2Config, NOT of V21Config: v2.2 is v2 plus those four
# changes, with the round-3 graph_query and graph build (no sinks kind, no dispatch routes). New arm
# names and a config class of their own, so the v2 and v2.1 arms' configs, identity hashes and
# behaviour stay exactly as they were.
# --------------------------------------------------------------------------- #

V22ArmName = Literal["ares-blue-v22", "ares-blue-v22-sweep"]
V22_ARM_NAMES: tuple[str, ...] = V22ArmName.__args__  # type: ignore[attr-defined]
NudgeStyle = Literal["act", "root_cause"]


class V22Config(V2Config):
    """One v2.2 arm configuration (``configs/blue/v22/*.yaml``): everything a v2 config has, and
    the two switches of the gate and the nudge (the prompt changes are the arm's)."""

    arm: V22ArmName  # type: ignore[assignment]
    # root cause 3: ONE search over the report's own words passes the graph-first gate before the
    # first graph_query (off: the round-3 gate)
    graph_first_lexical: bool = True
    # root cause 4: what the no-progress nudge asks for. "act": the round-3 text (state the
    # hypothesis, then make the edit); "root_cause": the root cause and why the other fixes
    # considered would not close it, with no push to edit
    nudge_style: NudgeStyle = "root_cause"
    # root cause 4: a later first nudge than round 3's 30 calls (0: off)
    no_progress_nudge: int = Field(40, ge=0, le=200)


def load_v22_config(path: str | Path) -> V22Config:
    """Load and validate one ``configs/blue/v22/*.yaml`` file."""
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"{p}: cannot read v2.2 config: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: a v2.2 config must be a YAML mapping")
    try:
        return V22Config.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"{p}: invalid v2.2 config: {exc}") from exc
