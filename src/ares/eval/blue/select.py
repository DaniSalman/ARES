"""Champion selection on the dev screen (explore design §5, M2-fix V4).

:func:`select_champion` applies the pre-registered champion rule (design §5
step 4) to the reference-condition ``dev`` runs of the compared configurations,
and refuses (:class:`IncompleteScreenError`) a screen that is incomplete or
unbalanced. The coverage rule: every compared configuration (arm + comment
policy + config hash, under one budget hash) must have

- exactly the same (case, exposure, repetition) cells, one run per cell;
- every planned dev case;
- at least :data:`MIN_REPS` repetitions of every (case, exposure);
- the same code commit, model, temperature and budget as every other one.

A screen that stopped early (spend cap, infrastructure abort) keeps only
complete cells (``run_eval``), and a resume in the same ``--out`` directory
appends config-qualified runs until the screen is complete. Each configuration
is evaluated into its own ``--out`` directory (one arm label must not span two
configurations in one report); pass their records together here.

The rule: pick the highest dev ``strict_fix`` (mean of per-case means). The tie
band is a difference of at most one dev case's worth of per-case success
(``1 / n_cases``) or overlapping case-level bootstrap 95% CIs. Within the band,
prefer the simpler arm (single < phased < sweep < sample), then the lower cost
per strict fix.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import BASE_TOOLS, RunRecord
from ares.eval.blue.stats import cluster_bootstrap

MIN_REPS = 3
ARM_ORDER = ("ares-blue-single", "ares-blue-phased", "ares-blue-sweep", "ares-blue-sample")
ConfigKey = tuple[str, str, str]  # (arm, config identity, budget hash)


class IncompleteScreenError(ValueError):
    """The dev screen cannot be used to select a champion."""


@dataclass(frozen=True)
class ConfigScore:
    key: ConfigKey
    strict_fix: float  # mean of per-case means
    ci: tuple[float, float]
    n_runs: int
    n_cases: int
    cost_per_strict_fix: float  # inf when nothing was fixed


@dataclass(frozen=True)
class Selection:
    champion: ConfigScore
    band: tuple[ConfigKey, ...]  # the tie band, in preference order
    scores: tuple[ConfigScore, ...]  # every compared config, best strict_fix first


def screen_records(records: Iterable[RunRecord]) -> list[RunRecord]:
    """The reference-condition ``dev`` runs (clean comments, base tools, no C-big)."""
    return [r for r in records if r.split == "dev" and r.corpus != "C-big"
            and r.comments == "clean" and r.tools == BASE_TOOLS]


def _one(values: set[object], what: str) -> None:
    if len(values) > 1:
        raise IncompleteScreenError(
            f"the screen mixes {what} {sorted(map(str, values))}; every configuration "
            "must run at the same one")


def check_screen(records: Iterable[RunRecord], planned_cases: Iterable[str], *,
                 min_reps: int = MIN_REPS) -> dict[ConfigKey, list[RunRecord]]:
    """The screen's runs per configuration; raises :class:`IncompleteScreenError`."""
    recs = screen_records(records)
    planned = set(planned_cases)
    if not planned:
        raise IncompleteScreenError("no planned dev cases given")
    if not recs:
        raise IncompleteScreenError("no reference-condition dev runs")
    groups: dict[ConfigKey, list[RunRecord]] = defaultdict(list)
    for r in recs:
        groups[r.config_key].append(r)
    for (arm, config, bhash), _ in sorted(groups.items()):
        if not config or not bhash:
            raise IncompleteScreenError(
                f"{arm} runs carry no config identity or budget (legacy or non-ARES "
                "records); a screen compares recorded configurations only")
    _one({r.commit for r in recs}, "code commits")
    _one({r.model_name for r in recs}, "models")
    _one({r.temperature for r in recs}, "temperatures")
    if any(r.temperature is None for r in recs):
        raise IncompleteScreenError("runs with an unrecorded temperature")
    _one({r.budget_hash for r in recs}, "budgets")
    cells: dict[ConfigKey, Counter[tuple[str, str, int]]] = {
        k: Counter((r.case_id, r.exposure, r.repetition) for r in v)
        for k, v in groups.items()}
    for k, c in sorted(cells.items()):
        dup = sorted(cell for cell, n in c.items() if n > 1)
        if dup:
            raise IncompleteScreenError(f"{k[1]}: more than one run of cell(s) {dup[:3]}")
    union = set().union(*(set(c) for c in cells.values()))
    for k, c in sorted(cells.items()):
        missing = union - set(c)
        if missing:
            raise IncompleteScreenError(
                f"incomplete screen: {k[1]} lacks {len(missing)} cell(s) the others have, "
                f"e.g. {sorted(missing)[:3]}; resume it in its --out directory")
        cases = {case for case, _, _ in c}
        if planned - cases:
            raise IncompleteScreenError(
                f"incomplete screen: {k[1]} has no runs of planned dev case(s) "
                f"{sorted(planned - cases)}")
        extra = cases - planned
        if extra:
            raise IncompleteScreenError(
                f"{k[1]} has runs of case(s) {sorted(extra)} that are not planned dev cases")
        reps: Counter[tuple[str, str]] = Counter((case, exp) for case, exp, _ in c)
        short = sorted(ce for ce, n in reps.items() if n < min_reps)
        if short:
            raise IncompleteScreenError(
                f"incomplete screen: {k[1]} has fewer than {min_reps} repetitions of "
                f"{short[:3]}")
    return dict(groups)


def _strict(r: RunRecord) -> bool:
    return bool(m.funnel(r).strict_fix)


def _score(key: ConfigKey, recs: Sequence[RunRecord], n_resamples: int,
           seed: int) -> ConfigScore:
    means = m.case_means(recs, _strict)
    ci = cluster_bootstrap(m.case_values(recs, _strict), n_resamples=n_resamples, seed=seed)
    fixes = sum(_strict(r) for r in recs)
    cost = sum(r.cost_usd + r.attempts_cost_usd for r in recs)
    return ConfigScore(key=key, strict_fix=sum(means.values()) / len(means),
                       ci=(ci.low, ci.high), n_runs=len(recs), n_cases=len(means),
                       cost_per_strict_fix=cost / fixes if fixes else math.inf)


def _simplicity(arm: str) -> int:
    return ARM_ORDER.index(arm) if arm in ARM_ORDER else len(ARM_ORDER)


def select_champion(records: Iterable[RunRecord], planned_cases: Iterable[str], *,
                    min_reps: int = MIN_REPS, n_resamples: int = 10_000,
                    seed: int = 0) -> Selection:
    """The champion of a complete, balanced dev screen (see the module docstring)."""
    groups = check_screen(records, planned_cases, min_reps=min_reps)
    scores = sorted((_score(k, v, n_resamples, seed) for k, v in groups.items()),
                    key=lambda s: (-s.strict_fix, s.key))
    best = scores[0]
    eps = 1e-9
    band = [s for s in scores
            if best.strict_fix - s.strict_fix <= 1 / best.n_cases + eps
            or (s.ci[1] >= best.ci[0] - eps and s.ci[0] <= best.ci[1] + eps)]
    band.sort(key=lambda s: (_simplicity(s.key[0]), s.cost_per_strict_fix, s.key))
    return Selection(champion=band[0], band=tuple(s.key for s in band), scores=tuple(scores))
