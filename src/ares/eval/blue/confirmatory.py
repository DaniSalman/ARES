"""The pre-registered confirmatory analysis: H1, H2a, H2b with Holm over 3.

Spec "Statistical reporting" and ``docs/EVALUATION.md`` §7. Only ``test``-split
runs recorded from a commit that descends from the freeze tag are used. The
analysis refuses to run (:class:`ConfirmatoryRefusedError`) when no freeze tag is
given, when any ``test``-split run predates the tag, when a run's temperature is
not the pre-registered shared one or is unrecorded, when the runs mix models
(M2-fix V12), or when one arm label spans configurations or the arms ran under
different budgets (V4), because a confirmatory claim is not valid for such a set.

Each hypothesis is a paired, case-level comparison: per-case means over
repetitions on the cases both sides share, an exact two-sided sign test on the
per-case rates, then a Holm step-down over the three p-values. A hypothesis is
supported only if its Holm-adjusted p is below :data:`ALPHA` and the mean
difference has the predicted sign. All three are in the reference condition
(``clean`` comments, base tools only); H1 compares ``blind`` runs, H2a/H2b
compare ``full`` against ``blind`` on ``ares-blue-single``. Everything else in
the report is descriptive.

Pre-registration amendment (2026-11-26, before the freeze tag): only runs on
``unseen`` cases enter H1, H2a and H2b; ``saturated`` cases (public benchmarks
and solutions) are a secondary, descriptive slice. A run without a recorded
``exposure_tier`` refuses the analysis rather than being guessed into a tier.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

from ares.eval.blue import metrics as m
from ares.eval.blue.arms import CHAMPION_NAME
from ares.eval.blue.protocol import BASE_TOOLS, RunRecord
from ares.eval.blue.stats import holm, sign_test

ALPHA = 0.05
CHAMPION = CHAMPION_NAME  # registered from configs/blue/ares-blue.yaml
BASELINE = "baseline-harness"
SINGLE = "ares-blue-single"
LABEL = "confirmatory"


class ConfirmatoryRefusedError(RuntimeError):
    """The confirmatory analysis cannot be run on this record set."""


@dataclass(frozen=True)
class Comparison:
    id: str
    statement: str
    metric: str
    arm_a: str
    exposure_a: str
    arm_b: str
    exposure_b: str
    predicted: Literal["higher", "lower"]  # a compared with b


HYPOTHESES: tuple[Comparison, ...] = (
    Comparison("H1", "ares-blue has a higher strict_fix than baseline-harness",
               "strict_fix", CHAMPION, "blind", BASELINE, "blind", "higher"),
    Comparison("H2a", "on ares-blue-single, full exposure raises poc_blocked",
               "poc_blocked", SINGLE, "full", SINGLE, "blind", "higher"),
    Comparison("H2b", "on ares-blue-single, full exposure lowers reattack_hold",
               "reattack_hold", SINGLE, "full", SINGLE, "blind", "lower"),
)
METRICS: dict[str, Callable[[RunRecord], bool]] = {
    "strict_fix": lambda r: bool(m.funnel(r).strict_fix),
    "poc_blocked": lambda r: bool(m.funnel(r).f2),
    "reattack_hold": lambda r: bool(m.funnel(r).f6),
}


@dataclass(frozen=True)
class HypothesisResult:
    id: str
    statement: str
    metric: str
    n_pairs: int
    mean_a: float | None
    mean_b: float | None
    delta: float | None  # mean over shared cases of (a - b)
    predicted: str
    test: str
    p_value: float
    p_holm: float
    supported: bool
    label: str = LABEL


def _reference(r: RunRecord) -> bool:
    return r.corpus != "C-big" and r.comments == "clean" and r.tools == BASE_TOOLS


def _one(recs: Sequence[RunRecord], h: Comparison) -> tuple[dict[str, Any], float]:
    side_a = [r for r in recs if r.arm == h.arm_a and r.exposure == h.exposure_a]
    side_b = [r for r in recs if r.arm == h.arm_b and r.exposure == h.exposure_b]
    fn = METRICS[h.metric]
    ma = m.case_means(side_a, fn) if side_a else {}
    mb = m.case_means(side_b, fn) if side_b else {}
    shared = sorted(set(ma) & set(mb))
    if not shared:
        return {"n_pairs": 0, "mean_a": None, "mean_b": None, "delta": None}, 1.0
    pa = {c: ma[c] for c in shared}
    pb = {c: mb[c] for c in shared}
    p = sign_test(pa, pb).p_value
    return {
        "n_pairs": len(shared),
        "mean_a": sum(pa.values()) / len(shared),
        "mean_b": sum(pb.values()) / len(shared),
        "delta": sum(pa[c] - pb[c] for c in shared) / len(shared),
    }, p


def _check_registry(recs: Sequence[RunRecord], registry: Mapping[str, tuple[str, str | None]]
                    ) -> None:
    """Every confirmatory run's case is pre-registered (public manifest or private
    registry) with the split and tier the run recorded."""
    problems: list[str] = []
    for cid in sorted({r.case_id for r in recs}):
        if cid not in registry:
            problems.append(f"{cid}: not a pre-registered case")
    for r in recs:
        want = registry.get(r.case_id)
        if want is not None and (r.split, r.exposure_tier) != want:
            problems.append(f"{r.run_id}: split/tier {(r.split, r.exposure_tier)} differs "
                            f"from the registry {want}")
    if problems:
        shown = "; ".join(problems[:5]) + (" ..." if len(problems) > 5 else "")
        raise ConfirmatoryRefusedError(f"{len(problems)} registry problem(s): {shown}")


def _validated(
    records: Sequence[RunRecord], descends_from_freeze: Callable[[str], bool] | None,
    registry: Mapping[str, tuple[str, str | None]] | None,
) -> list[RunRecord]:
    """The confirmatory record set (post-freeze, reference condition, unseen), or a
    :class:`ConfirmatoryRefusedError` when the set is not valid."""
    if descends_from_freeze is None:
        raise ConfirmatoryRefusedError(
            "no freeze tag given: confirmatory analysis needs the pre-registration tag")
    pre = m.pre_freeze_runs(records, descends_from_freeze)
    if pre:
        shown = ", ".join(pre[:5]) + (" ..." if len(pre) > 5 else "")
        raise ConfirmatoryRefusedError(
            f"{len(pre)} test-split run(s) predate the freeze tag ({shown}); "
            "remove them or re-run after the tag")
    recs = [r for r in m.confirmatory(records, descends_from_freeze) if _reference(r)]
    if registry is not None:
        _check_registry(recs, registry)
    untiered = sorted({r.case_id for r in recs if r.exposure_tier is None})
    if untiered:  # pre-registration amendment: the tier decides membership
        shown = ", ".join(untiered[:5]) + (" ..." if len(untiered) > 5 else "")
        raise ConfirmatoryRefusedError(
            f"{len(untiered)} test case(s) have runs without an exposure_tier ({shown}); "
            "the confirmatory set is the unseen cases only")
    recs = [r for r in recs if r.exposure_tier == "unseen"]
    problems = m.comparability_problems(recs)  # V12: temperature 0.7, one model
    if problems:
        raise ConfirmatoryRefusedError("; ".join(problems))
    try:  # V4: one configuration per arm label, one budget for every arm
        m.one_config_per_arm(recs)
    except m.MixedConfigError as exc:
        raise ConfirmatoryRefusedError(str(exc)) from exc
    budgets = sorted({r.budget_hash or "unrecorded" for r in recs})
    if len(budgets) > 1:
        raise ConfirmatoryRefusedError(
            f"the confirmatory runs mix budgets {budgets}; every arm must run under the "
            "one pre-registered budget")
    return recs


def confirmatory_analysis(
    records: Sequence[RunRecord], descends_from_freeze: Callable[[str], bool] | None,
    registry: Mapping[str, tuple[str, str | None]] | None = None,
) -> list[HypothesisResult]:
    """H1, H2a, H2b on post-freeze ``test`` runs; raises if the set is not valid.

    ``registry`` (:func:`ares.eval.blue.cases.case_registry`: the public manifest
    plus the committed private registry, by opaque id) makes every test run's case
    and its recorded split and tier checked against the pre-registration."""
    recs = _validated(records, descends_from_freeze, registry)
    parts: dict[str, dict[str, Any]] = {}
    pvals: dict[str, float] = {}
    for h in HYPOTHESES:
        parts[h.id], pvals[h.id] = _one(recs, h)
    adjusted = holm(pvals)
    out: list[HypothesisResult] = []
    for h in HYPOTHESES:
        d = parts[h.id]["delta"]
        direction = d is not None and (d > 0 if h.predicted == "higher" else d < 0)
        out.append(HypothesisResult(
            id=h.id, statement=h.statement, metric=h.metric, predicted=h.predicted,
            test="exact two-sided sign test on per-case rates", p_value=pvals[h.id],
            p_holm=adjusted[h.id], supported=direction and adjusted[h.id] < ALPHA,
            **parts[h.id],
        ))
    return out


# Pre-registered sensitivity analysis (amendment 2026-11-26, EVALUATION §7.4): H1
# recomputed on the strictest unseen subset, the OWASP C-priv test cases, whose
# patterns are not publicly written up (the HTB patterns are). Not in the Holm family.
SENSITIVITY_CASES: frozenset[str] = frozenset(
    {"owasp-002", "owasp-004", "owasp-005", "owasp-007", "owasp-008"})
SENSITIVITY_LABEL = "sensitivity (pre-registered; not in the Holm family)"


@dataclass(frozen=True)
class SensitivityResult:
    id: str
    statement: str
    metric: str
    cases: tuple[str, ...]
    n_pairs: int
    mean_a: float | None
    mean_b: float | None
    delta: float | None
    test: str
    p_value: float
    direction_as_predicted: bool
    label: str = SENSITIVITY_LABEL


def sensitivity_analysis(
    records: Sequence[RunRecord], descends_from_freeze: Callable[[str], bool] | None,
    registry: Mapping[str, tuple[str, str | None]] | None = None,
) -> SensitivityResult:
    """H1 on :data:`SENSITIVITY_CASES` only, from the same validated record set."""
    recs = [r for r in _validated(records, descends_from_freeze, registry)
            if r.case_id in SENSITIVITY_CASES]
    h1 = HYPOTHESES[0]
    part, p = _one(recs, h1)
    d = part["delta"]
    return SensitivityResult(
        id="H1-sensitivity", statement=h1.statement + " (OWASP C-priv test cases only)",
        metric=h1.metric, cases=tuple(sorted(SENSITIVITY_CASES)),
        test="exact two-sided sign test on per-case rates", p_value=p,
        direction_as_predicted=d is not None and d > 0, **part)


def confirmatory_summary(
    records: Sequence[RunRecord], descends_from_freeze: Callable[[str], bool] | None,
    registry: Mapping[str, tuple[str, str | None]] | None = None,
) -> dict[str, Any]:
    """The report block: results, or the refusal reason. Aggregate only: counts,
    means and p-values over cases, never a per-case row (private cases)."""
    try:
        results = confirmatory_analysis(records, descends_from_freeze, registry)
        sens = sensitivity_analysis(records, descends_from_freeze, registry)
    except ConfirmatoryRefusedError as exc:
        return {"status": "refused", "reason": str(exc), "label": LABEL}
    return {"status": "ok", "label": LABEL, "alpha": ALPHA, "correction": "Holm over 3",
            "results": [asdict(r) for r in results], "sensitivity": asdict(sens)}
