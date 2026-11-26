"""Statistics for the Blue evaluation (tasks 2.6a, 2.6b, 7.1b). Pure Python.

Spec "Statistical reporting": the case is the unit of analysis; rates are k/n
with a 95% interval from a case-level cluster bootstrap (seeded RNG, whole cases
resampled with all their repetitions); paired arm comparisons use a sign test or
Wilcoxon signed-rank on per-case rates, McNemar only on per-case majority
outcomes; Holm correction over the confirmatory family. Spec "Blue LLM judges":
Cohen's kappa for judge / human-label agreement.
"""

from __future__ import annotations

import math
import random
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass

Z95 = 1.959963984540054


# --------------------------------------------------------------------------- #
# 2.6a Intervals
# --------------------------------------------------------------------------- #


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for k successes in n (case counts)."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("need 0 <= k <= n")
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _mean_of_case_means(cases: Sequence[Sequence[float]]) -> float:
    return sum(sum(c) / len(c) for c in cases) / len(cases)


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile (numpy's default 'linear' method)."""
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


@dataclass(frozen=True)
class BootstrapCI:
    estimate: float
    low: float
    high: float
    n_cases: int
    n_resamples: int
    seed: int


def cluster_bootstrap(
    per_case: Mapping[str, Sequence[float]],
    *,
    n_resamples: int = 10_000,
    seed: int = 0,
    level: float = 0.95,
) -> BootstrapCI:
    """Case-level cluster bootstrap percentile CI of the mean of per-case means.

    Whole cases are resampled with replacement, each carrying all its
    repetitions (spec scenario "Interval resamples cases"). Deterministic for a
    given ``seed``.
    """
    clusters = [list(v) for _, v in sorted(per_case.items()) if len(v) > 0]
    if not clusters:
        raise ValueError("no cases")
    rng = random.Random(seed)  # noqa: S311 - statistical resampling, not crypto
    n = len(clusters)
    stats = sorted(
        _mean_of_case_means([clusters[rng.randrange(n)] for _ in range(n)])
        for _ in range(n_resamples)
    )
    alpha = (1 - level) / 2
    return BootstrapCI(
        estimate=_mean_of_case_means(clusters),
        low=_percentile(stats, alpha),
        high=_percentile(stats, 1 - alpha),
        n_cases=n,
        n_resamples=n_resamples,
        seed=seed,
    )


@dataclass(frozen=True)
class WeightedCI:
    estimate: float
    low: float
    high: float
    n_cases: dict[str, int]  # per stratum
    weights: dict[str, float]
    n_resamples: int
    seed: int


def _weighted_mean(cases: Sequence[tuple[float, float]]) -> float:
    total = sum(w for _, w in cases)
    return sum(v * w for v, w in cases) / total


def weighted_stratified_bootstrap(
    per_case: Mapping[str, Sequence[float]],
    strata: Mapping[str, str],
    weights: Mapping[str, float],
    *,
    n_resamples: int = 10_000,
    seed: int = 0,
    level: float = 0.95,
) -> WeightedCI:
    """Case-weighted mean of per-case rates, with a stratified case-level bootstrap.

    Spec "Exposure tiers and the weighted pooled score": each case's rate is the
    mean of its repetitions and carries the weight of its stratum (per case, never
    per run). Each resample draws, within every stratum, as many whole cases (with
    replacement) as the stratum has. With equal weights the estimate is the plain
    mean of per-case means. Deterministic for a given ``seed``.
    """
    groups: dict[str, list[float]] = {}
    for case, values in sorted(per_case.items()):
        if not values:
            continue
        stratum = strata[case]
        if stratum not in weights or weights[stratum] <= 0:
            raise ValueError(f"no positive weight for stratum {stratum!r} (case {case})")
        groups.setdefault(stratum, []).append(sum(values) / len(values))
    if not groups:
        raise ValueError("no cases")
    pairs = [(v, float(weights[st])) for st, vals in sorted(groups.items()) for v in vals]
    rng = random.Random(seed)  # noqa: S311 - statistical resampling, not crypto
    stats = []
    for _ in range(n_resamples):
        sample = [(vals[rng.randrange(len(vals))], float(weights[st]))
                  for st, vals in sorted(groups.items()) for _ in vals]
        stats.append(_weighted_mean(sample))
    stats.sort()
    alpha = (1 - level) / 2
    return WeightedCI(
        estimate=_weighted_mean(pairs),
        low=_percentile(stats, alpha),
        high=_percentile(stats, 1 - alpha),
        n_cases={st: len(vals) for st, vals in sorted(groups.items())},
        weights={st: float(weights[st]) for st in sorted(groups)},
        n_resamples=n_resamples,
        seed=seed,
    )


# --------------------------------------------------------------------------- #
# 2.6b Paired tests and multiplicity
# --------------------------------------------------------------------------- #


def binom_two_sided(k: int, n: int) -> float:
    """Exact two-sided binomial p-value for p = 0.5 (doubled smaller tail)."""
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2**n
    return min(1.0, 2 * tail)


@dataclass(frozen=True)
class PairedTest:
    statistic: float
    p_value: float
    n: int  # non-zero pairs used


def _diffs(a: Mapping[str, float], b: Mapping[str, float]) -> list[float]:
    if set(a) != set(b):
        raise ValueError("paired tests need the same cases in both arms")
    return [a[c] - b[c] for c in sorted(a)]


def sign_test(a: Mapping[str, float], b: Mapping[str, float]) -> PairedTest:
    """Two-sided exact sign test on per-case rates; ties (zero differences) dropped."""
    d = [x for x in _diffs(a, b) if x != 0]
    pos = sum(1 for x in d if x > 0)
    return PairedTest(statistic=pos, p_value=binom_two_sided(pos, len(d)), n=len(d))


def _ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        mid = (i + j) / 2 + 1
        for t in range(i, j + 1):
            ranks[order[t]] = mid
        i = j + 1
    return ranks


def wilcoxon(
    a: Mapping[str, float], b: Mapping[str, float], *, exact_max_n: int = 25
) -> PairedTest:
    """Two-sided Wilcoxon signed-rank test on per-case rates.

    Zero differences are dropped (Wilcoxon's method) and tied |d| get mid-ranks.
    Statistic is ``W+`` (sum of positive ranks). For n <= ``exact_max_n`` the
    p-value is exact (the null distribution of doubled mid-ranks is enumerated);
    otherwise a normal approximation with tie and continuity correction is used.
    """
    d = [x for x in _diffs(a, b) if x != 0]
    n = len(d)
    if n == 0:
        return PairedTest(statistic=0.0, p_value=1.0, n=0)
    ranks = _ranks([abs(x) for x in d])
    w_plus = sum(r for r, x in zip(ranks, d, strict=True) if x > 0)
    if n <= exact_max_n:
        doubled = [round(2 * r) for r in ranks]
        total = sum(doubled)
        counts = [0] * (total + 1)
        counts[0] = 1
        for r in doubled:
            for s in range(total, r - 1, -1):
                counts[s] += counts[s - r]
        obs = round(2 * w_plus)
        lower = sum(counts[: obs + 1])
        upper = sum(counts[obs:])
        p = min(1.0, 2 * min(lower, upper) / 2**n)
        return PairedTest(statistic=w_plus, p_value=p, n=n)
    mean = n * (n + 1) / 4
    ties: dict[float, int] = {}
    for rank in ranks:
        ties[rank] = ties.get(rank, 0) + 1
    tie_term = sum(t**3 - t for t in ties.values())
    var = n * (n + 1) * (2 * n + 1) / 24 - tie_term / 48
    z = (abs(w_plus - mean) - 0.5) / math.sqrt(var)
    p = math.erfc(max(z, 0.0) / math.sqrt(2))
    return PairedTest(statistic=w_plus, p_value=min(1.0, p), n=n)


@dataclass(frozen=True)
class McNemar:
    b: int  # arm A majority-success, arm B majority-failure
    c: int  # arm A majority-failure, arm B majority-success
    p_value: float


def majority(rate: float) -> bool:
    """Per-case majority outcome: success in more than half of the repetitions."""
    return rate > 0.5


def mcnemar(a: Mapping[str, float], b: Mapping[str, float]) -> McNemar:
    """Exact McNemar on per-case *majority* outcomes (never on individual runs)."""
    if set(a) != set(b):
        raise ValueError("paired tests need the same cases in both arms")
    bb = sum(1 for c in a if majority(a[c]) and not majority(b[c]))
    cc = sum(1 for c in a if not majority(a[c]) and majority(b[c]))
    return McNemar(b=bb, c=cc, p_value=binom_two_sided(min(bb, cc), bb + cc))


def holm(p_values: Mapping[str, float]) -> dict[str, float]:
    """Holm step-down adjusted p-values (monotone, capped at 1)."""
    items = sorted(p_values.items(), key=lambda kv: kv[1])
    m = len(items)
    out: dict[str, float] = {}
    running = 0.0
    for i, (name, p) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[name] = running
    return out


# --------------------------------------------------------------------------- #
# 7.1b Agreement
# --------------------------------------------------------------------------- #


def cohen_kappa(x: Sequence[Hashable], y: Sequence[Hashable]) -> float | None:
    """Cohen's kappa between two raters; ``None`` when undefined (p_e == 1)."""
    if len(x) != len(y):
        raise ValueError("raters must label the same items")
    n = len(x)
    if n == 0:
        return None
    po = sum(1 for a, b in zip(x, y, strict=True) if a == b) / n
    cats = set(x) | set(y)
    pe = sum((list(x).count(c) / n) * (list(y).count(c) / n) for c in cats)
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


def kappa_against(
    labels: Mapping[str, bool], metrics: Mapping[str, Mapping[str, bool]]
) -> dict[str, float | None]:
    """Kappa of run-level labels against each mechanical metric, on shared run ids.

    Task 7.1b: ``metrics`` maps a metric name (``poc_blocked``, ``available_fix``,
    ``strict_fix``, ...) to ``{run_id: value}``.
    """
    out: dict[str, float | None] = {}
    for name, values in metrics.items():
        ids = sorted(set(labels) & set(values))
        out[name] = cohen_kappa([labels[i] for i in ids], [values[i] for i in ids])
    return out
