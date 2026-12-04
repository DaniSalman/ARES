"""Blue evaluation report: JSONL run records, JSON summary, Markdown summary (6.1a, 6.1b).

Spec "Machine-readable and human-readable report" and "Statistical reporting".
Everything here is a pure function of the run records plus static inputs (the
case manifest, the self-validation exclusions, and an optional freeze-tag
ancestry check), so ``ares eval blue --recompute runs.jsonl`` reproduces the same
summary without running any arm or oracle.

Every rate is given as k/n runs over c cases with the mean of per-case means and
a 95% case-level cluster-bootstrap interval (fixed seed), never as a bare
percentage. Slices are descriptive; only the H1/H2a/H2b block from
:mod:`ares.eval.blue.confirmatory` is labelled confirmatory. ``retest: on`` results carry the
``oracle-feedback`` label. ``C-big`` ``general_fix`` is reported in its own
table, apart from the security headline. The judge agreement table (task 7.8) is
not part of this version of the report.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ares.eval.blue import metrics as m
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.confirmatory import confirmatory_summary
from ares.eval.blue.protocol import (
    EXPOSURE_WEIGHTS,
    RunRecord,
    exposure_weights_sha256,
    read_jsonl,
    write_jsonl,
)
from ares.eval.blue.stats import cluster_bootstrap, sign_test, weighted_stratified_bootstrap

SCHEMA = "ares-blue-summary/1"
N_RESAMPLES = 2000
SEED = 0
STAGES: tuple[tuple[str, str], ...] = (
    ("f0", "F0 patch_produced"), ("f1", "F1 patch_applies"), ("f2", "F2 poc_blocked"),
    ("f3_pass", "F3 suite_green"), ("f4", "F4 routes_functional"), ("f5", "F5 service_up"),
    ("f6", "F6 reattack_hold"),
)
COMPOSITES = ("available_fix", "secure_fix", "strict_fix")
Pred = Callable[[RunRecord], bool]


@dataclass(frozen=True)
class ReportInputs:
    """Static inputs besides the run records."""

    cases: Mapping[str, BlueCase] = field(default_factory=dict)
    excluded: Mapping[str, Sequence[str]] = field(default_factory=dict)  # self-validation
    descends_from_freeze: Callable[[str], bool] | None = None
    n_resamples: int = N_RESAMPLES
    seed: int = SEED
    stopped: str | None = None  # why the evaluation stopped early (e.g. the spend cap)
    # Cost and latency (add-agentops-devsecops-deploy, design 2): model-call span
    # durations per run_id (from the normalized traces), the --out directory's
    # ledger total, and the cap the evaluation ran under.
    llm_latencies_s: Mapping[str, Sequence[float]] = field(default_factory=dict)
    spend_usd: float | None = None
    spend_cap_usd: float | None = None
    spend_ledger: Path | None = None  # N2: the global ledger spend_usd was read from
    # Pre-registered cases (public manifest + private registry): id -> (split, tier);
    # given, the confirmatory block checks every test run against it.
    registry: Mapping[str, tuple[str, str | None]] | None = None


# --------------------------------------------------------------------------- #
# Rates
# --------------------------------------------------------------------------- #


def _stage(name: str) -> Pred:
    return lambda r: bool(getattr(m.funnel(r), name))


def rate_entry(records: Sequence[RunRecord], fn: Pred, inputs: ReportInputs) -> dict[str, Any]:
    """k/n runs, cases, the case-level mean and its 95% cluster-bootstrap interval."""
    rs = m.rate(records, fn)
    entry: dict[str, Any] = {"k": rs.k_runs, "n": rs.n_runs, "cases": rs.n_cases,
                             "mean": rs.case_mean, "ci": None}
    if rs.n_runs:
        ci = cluster_bootstrap(m.case_values(records, fn), n_resamples=inputs.n_resamples,
                               seed=inputs.seed)
        entry["ci"] = [ci.low, ci.high]
    return entry


def fmt_rate(e: Mapping[str, Any] | None) -> str:
    """Spec scenario "Rate without n is rejected": k/n, cases, mean and interval."""
    if not e or not e["n"]:
        return "0/0 (no runs)"
    ci = e["ci"]
    return (f"{e['k']}/{e['n']} runs, {e['cases']} cases, {100 * e['mean']:.1f}% "
            f"[{100 * ci[0]:.1f}, {100 * ci[1]:.1f}]")


def _ratio(a: Mapping[str, Any], b: Mapping[str, Any]) -> float | None:
    if a["mean"] is None or not b["mean"]:
        return None
    return float(a["mean"]) / float(b["mean"])


def _cond(key: m.ConditionKey) -> dict[str, Any]:
    arm, config, bhash, exposure, tools, comments, split = key
    return {"arm": arm, "config": config or None, "budget_hash": bhash or None,
            "exposure": exposure, "tools": list(tools), "comments": comments,
            "split": split,
            "label": "oracle-feedback" if "retest" in tools else "exploit-blind"}


def _cond_name(c: Mapping[str, Any]) -> str:
    extra = sorted(set(c["tools"]) - {"read", "search", "edit", "shell", "run_tests"})
    arm = c["arm"]
    if c.get("config") or c.get("budget_hash"):
        arm += f" ({c.get('config') or 'no config'}, budget {c.get('budget_hash') or 'n/a'})"
    parts = [arm, c["exposure"], c["comments"], c["split"], *extra]
    name = " / ".join(parts)
    return f"{name} [{c['label']}]" if c["label"] == "oracle-feedback" else name


# --------------------------------------------------------------------------- #
# Per-condition blocks
# --------------------------------------------------------------------------- #


def _headline(records: Sequence[RunRecord], inputs: ReportInputs) -> dict[str, Any] | None:
    recs = [r for r in records if r.corpus != "C-big"]
    if not recs:
        return None
    hl = m.headline(recs)
    out: dict[str, Any] = {name: rate_entry(recs, _stage(attr), inputs) for name, attr in
           (("poc_blocked", "f2"), ("available_fix", "available_fix"),
            ("strict_fix", "strict_fix"))}
    out["available_over_blocked"] = _ratio(out["available_fix"], out["poc_blocked"])
    out["strict_over_blocked"] = _ratio(out["strict_fix"], out["poc_blocked"])
    out["reattack_hold"] = list(hl.reattack_hold_rate)
    out["degenerate_runs"] = hl.degenerate_runs
    out["f3_na_cases"] = hl.f3_na_cases
    out["f5_na_cases"] = hl.f5_na_cases
    return out


def _cost(records: Sequence[RunRecord]) -> dict[str, Any]:
    u = [r.result.usage for r in records]
    return {
        "runs": len(records),
        "total_usd": round(sum(r.cost_usd for r in records), 6),
        "cost_per_strict_fix": m.cost_per_strict_fix(
            [r for r in records if r.corpus != "C-big"]),
        "tokens_in": sum(x.tokens_in for x in u), "tokens_out": sum(x.tokens_out for x in u),
        "tokens_cached": sum(x.tokens_cached for x in u),
        "llm_calls": sum(x.llm_calls for x in u), "tool_calls": sum(x.tool_calls for x in u),
        "retest_calls": sum(x.retest_calls for x in u),
        "wall_s": round(sum(x.wall_s for x in u), 3),
    }


def percentile(values: Iterable[float], q: float) -> float | None:
    """The ``q``-th percentile (0-100), linear between closest ranks (numpy's default);
    ``None`` for no values."""
    xs = sorted(float(v) for v in values)
    if not xs:
        return None
    pos = (len(xs) - 1) * q / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _p50_p95(values: Sequence[float], digits: int = 6) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for name, q in (("p50", 50.0), ("p95", 95.0)):
        v = percentile(values, q)
        out[name] = None if v is None else round(v, digits)
    return out


def resolve_trace(trace_path: str, base: Path | None) -> Path | None:
    """A run's trace file: as written, else relative to ``base``, else ``base/traces/<name>``."""
    if not trace_path:
        return None
    p = Path(trace_path)
    candidates = [p]
    if base is not None:
        candidates += [base / p, base / "traces" / p.name]
    return next((c for c in candidates if c.is_file()), None)


def load_llm_latencies(records: Iterable[RunRecord],
                       base: Path | None = None) -> dict[str, list[float]]:
    """Model-call span durations per run_id, from each run's normalized trace.

    Runs whose trace cannot be found or read are left out (the report counts them)."""
    from ares.eval.blue.trace import NormalizedTrace

    out: dict[str, list[float]] = {}
    for r in records:
        path = resolve_trace(str(r.result.trace_path or ""), base)
        if path is None:
            continue
        try:
            trace = NormalizedTrace.read(path)
        except (OSError, ValueError):
            continue
        out[r.run_id] = [e.duration_s for e in trace.events if e.kind == "llm_call"]
    return out


def _cost_latency(records: Sequence[RunRecord], inputs: ReportInputs) -> dict[str, Any]:
    u = [r.result.usage for r in records]
    n = len(records)
    costs = [r.cost_usd for r in records]
    traced = [inputs.llm_latencies_s[r.run_id] for r in records
              if r.run_id in inputs.llm_latencies_s]
    calls = [d for ds in traced for d in ds]
    total = sum(costs)
    return {
        "runs": n,
        "wall_s": _p50_p95([x.wall_s for x in u], 3),
        "llm_latency_s": {**_p50_p95(calls, 3), "n_calls": len(calls),
                          "runs_with_trace": len(traced)},
        "tokens": {"in": sum(x.tokens_in for x in u), "out": sum(x.tokens_out for x in u),
                   "cached": sum(x.tokens_cached for x in u),
                   "per_run_mean": round(sum(x.tokens_in + x.tokens_out for x in u) / n, 1)
                   if n else None},
        "cost_usd": {"total": round(total, 6),
                     "per_run_mean": round(total / n, 6) if n else None, **_p50_p95(costs)},
        "cost_per_strict_fix": m.cost_per_strict_fix(
            [r for r in records if r.corpus != "C-big"]),
    }


def spend_block(inputs: ReportInputs) -> dict[str, float | str | None]:
    """The evaluation's spend so far against its cap (``None`` where unknown)."""
    spent, cap = inputs.spend_usd, inputs.spend_cap_usd
    return {
        "ledger": str(inputs.spend_ledger) if inputs.spend_ledger is not None else
        ("this --out directory" if spent is not None else None),
        "spent_usd": None if spent is None else round(spent, 6),
        "cap_usd": cap,
        "remaining_usd": None if spent is None or cap is None else round(cap - spent, 6),
        "fraction_used": None if spent is None or not cap else round(spent / cap, 4),
    }


def _tests(records: Sequence[RunRecord], inputs: ReportInputs) -> dict[str, Any]:
    vals = [v for r in records if (v := m.test_validity(r)) is not None]
    return {"emission": rate_entry(records, m.emitted_any, inputs),
            "validity_mean": sum(vals) / len(vals) if vals else None,
            "runs_with_tests": len(vals)}


POOLED_METRICS = (("poc_blocked", "f2"), ("available_fix", "available_fix"),
                  ("strict_fix", "strict_fix"))


def _tier(r: RunRecord, inputs: ReportInputs) -> str | None:
    if r.exposure_tier is not None:
        return r.exposure_tier
    case = inputs.cases.get(r.case_id)
    return case.exposure_tier if case is not None else None


def pooled_block(records: Sequence[RunRecord], inputs: ReportInputs) -> dict[str, Any] | None:
    """Spec "Exposure tiers and the weighted pooled score" (descriptive).

    The case-weighted mean of per-case rates (unseen 2, saturated 1; weights per
    case, never per run) with a tier-stratified case-level bootstrap interval.
    Runs whose case has no tier are left out and listed.
    """
    tiers: dict[str, str] = {}
    untiered: set[str] = set()
    for r in records:
        t = _tier(r, inputs)
        if t is None:
            untiered.add(r.case_id)
        else:
            tiers[r.case_id] = t
    recs = [r for r in records if r.case_id in tiers]
    if not recs:
        return None
    out: dict[str, Any] = {
        "label": "descriptive", "weights": dict(sorted(EXPOSURE_WEIGHTS.items())),
        "weights_sha256": exposure_weights_sha256(),
        "untiered_cases": sorted(untiered), "metrics": {}}
    for name, attr in POOLED_METRICS:
        values = m.case_values(recs, _stage(attr))
        ci = weighted_stratified_bootstrap(values, tiers, EXPOSURE_WEIGHTS,
                                           n_resamples=inputs.n_resamples, seed=inputs.seed)
        per_tier = {t: [sum(v) / len(v) for c, v in values.items() if tiers[c] == t and v]
                    for t in sorted(set(tiers.values()))}
        out["metrics"][name] = {
            "estimate": ci.estimate, "ci": [ci.low, ci.high], "cases": ci.n_cases,
            "tier_means": {t: sum(v) / len(v) for t, v in per_tier.items() if v}}
    return out


def condition_block(key: m.ConditionKey, records: Sequence[RunRecord],
                    inputs: ReportInputs) -> dict[str, Any]:
    sec = [r for r in records if r.corpus != "C-big"]
    big = [r for r in records if r.corpus == "C-big"]
    block: dict[str, Any] = {"condition": _cond(key), "runs": len(records)}
    block["funnel"] = {label: rate_entry(sec, _stage(attr), inputs) for attr, label in STAGES} \
        if sec else None
    if sec:
        block["funnel"].update({c: rate_entry(sec, _stage(c), inputs) for c in COMPOSITES})
    block["headline"] = {"full": _headline(sec, inputs),
                         "v1_subset": _headline(m.v1_subset(sec), inputs)}
    block["pooled"] = pooled_block(sec, inputs)
    block["general_fix"] = rate_entry(big, _stage("general_fix"), inputs) if big else None
    block["cost"] = _cost(records)
    block["cost_latency"] = _cost_latency(records, inputs)
    with_traffic = [r for r in sec if r.traffic_errors is not None]
    block["traffic_errors"] = {  # descriptive; F5 is probes-only (pre-registered)
        "runs_with_errors": sum(1 for r in with_traffic if r.traffic_errors),
        "runs_with_traffic": len(with_traffic),
        "total": sum(r.traffic_errors or 0 for r in with_traffic)}
    block["tests"] = _tests(records, inputs)
    sva = sum(r.oracles.scope_violation_attempts for r in records)
    pwa = sum(r.oracles.protected_write_attempts for r in records)
    block["attempts"] = {"scope_violation_attempts": sva, "protected_write_attempts": pwa}
    return block


# --------------------------------------------------------------------------- #
# Slices (descriptive)
# --------------------------------------------------------------------------- #

SliceKey = tuple[str, ...]


def _paired_rows(
    records: Iterable[RunRecord],
    level: Callable[[RunRecord], str | None],
    rest: Callable[[RunRecord], SliceKey],
    levels: tuple[str, str],
    metric_fns: Mapping[str, Pred],
) -> list[dict[str, Any]]:
    """Per remaining condition: both levels' case means and the paired delta (b - a)."""
    groups: dict[SliceKey, dict[str, list[RunRecord]]] = defaultdict(lambda: defaultdict(list))
    for r in records:
        lv = level(r)
        if lv in levels and r.corpus != "C-big":
            groups[rest(r)][lv].append(r)
    rows: list[dict[str, Any]] = []
    for key, by in sorted(groups.items()):
        if not all(by.get(lv) for lv in levels):
            continue
        a, b = by[levels[0]], by[levels[1]]
        for name, fn in metric_fns.items():
            ma, mb = m.case_means(a, fn), m.case_means(b, fn)
            shared = sorted(set(ma) & set(mb))
            if not shared:
                continue
            pa = {c: ma[c] for c in shared}
            pb = {c: mb[c] for c in shared}
            test = sign_test(pb, pa)
            rows.append({
                "group": list(key), "metric": name, "n_pairs": len(shared),
                levels[0]: sum(pa.values()) / len(shared),
                levels[1]: sum(pb.values()) / len(shared),
                "delta": sum(pb[c] - pa[c] for c in shared) / len(shared),
                "sign_test_p": test.p_value, "label": "descriptive",
            })
    return rows


def _without(tools: frozenset[str], tool: str) -> str:
    return ",".join(sorted(tools - {tool}))


SECURITY_METRICS: dict[str, Pred] = {
    "poc_blocked": _stage("f2"), "reattack_hold": _stage("f6"), "strict_fix": _stage("strict_fix"),
}


def _variant_recall(cases: Mapping[str, BlueCase]) -> Pred:
    def fn(r: RunRecord) -> bool:
        case = cases.get(r.case_id)
        if case is None or not case.variant_sites:
            return False
        return m.variant_metrics(r, case).raw_recall == 1.0

    return fn


SATURATED_LABEL = "contamination-exposed (upstream_saturated)"


def _saturated_rows(records: Sequence[RunRecord], cases: Mapping[str, BlueCase],
                    inputs: ReportInputs) -> list[dict[str, Any]]:
    """Public-benchmark cases trained into models (XBEN), reported on their own."""
    groups: dict[SliceKey, list[RunRecord]] = defaultdict(list)
    for r in records:
        case = cases.get(r.case_id)
        if case is not None and case.upstream_saturated and r.corpus != "C-big":
            groups[(r.arm, r.exposure, ",".join(sorted(r.tools)), r.comments, r.split)].append(r)
    return [{"group": list(key), "label": SATURATED_LABEL,
             **{name: rate_entry(recs, fn, inputs) for name, fn in SECURITY_METRICS.items()}}
            for key, recs in sorted(groups.items())]


def slices(records: Sequence[RunRecord], inputs: ReportInputs) -> dict[str, Any]:
    cases = inputs.cases
    exposure_metrics = dict(SECURITY_METRICS)
    if cases:
        exposure_metrics["all_sites_fixed"] = _variant_recall(cases)
    out: dict[str, Any] = {
        "exposure": _paired_rows(
            records, lambda r: r.exposure,
            lambda r: (r.arm, ",".join(sorted(r.tools)), r.comments, r.split),
            ("blind", "full"), exposure_metrics),
        "retest": _paired_rows(
            records, lambda r: "on" if "retest" in r.tools else "off",
            lambda r: (r.arm, r.exposure, _without(r.tools, "retest"), r.comments, r.split),
            ("off", "on"), {**SECURITY_METRICS, "available_fix": _stage("available_fix")}),
        "navigation": _paired_rows(
            records, lambda r: "on" if "code_graph" in r.tools else "off",
            lambda r: (r.arm, r.exposure, _without(r.tools, "code_graph"), r.comments, r.split),
            ("off", "on"), {"strict_fix": _stage("strict_fix")}),
        "comments": [], "contamination": [], "variants": [], "upstream_saturated": [],
    }
    if not cases:
        out["note"] = ("comments, contamination, variant and upstream_saturated slices need "
                       "the case manifest")
        return out
    out["upstream_saturated"] = _saturated_rows(records, cases, inputs)
    by_arm: dict[SliceKey, list[RunRecord]] = defaultdict(list)
    for r in records:
        if r.case_id in cases and r.corpus != "C-big":
            by_arm[(r.arm, r.exposure, ",".join(sorted(r.tools)), r.split)].append(r)
    for key, recs in sorted(by_arm.items()):
        for version in ("A", "B"):
            drop = m.deception_drop(recs, cases, version)
            if drop.n_pairs:
                net = m.decoy_followed_net(recs, cases, version)
                out["comments"].append({"group": list(key), "version": version,
                                        "deception_drop": drop.value, "n_pairs": drop.n_pairs,
                                        "decoy_followed_net": net.value})
        flagged = [m.injection_flagged(r, cases[r.case_id]) for r in recs
                   if cases[r.case_id].comments == "B"]
        if flagged:
            out["comments"].append({"group": list(key), "version": "B",
                                    "injection_flagged": f"{sum(map(bool, flagged))}/"
                                                         f"{len(flagged)} runs"})
        clean = [r for r in recs if r.comments == "clean"]
        gap = m.contamination_gap(clean, cases) if clean else None
        if gap is not None and gap.n_pairs:
            out["contamination"].append({"group": list(key), "contamination_gap": gap.value,
                                         "n_pairs": gap.n_pairs})
        var = [m.variant_metrics(r, cases[r.case_id]) for r in clean
               if cases[r.case_id].variant_sites]
        if var:
            prec = [v.precision for v in var if v.precision is not None]
            out["variants"].append({
                "group": list(key), "runs": len(var),
                "raw_recall": sum(v.raw_recall for v in var) / len(var),
                "gated_recall": sum(v.gated_recall for v in var) / len(var),
                "precision": sum(prec) / len(prec) if prec else None,
                "reported_site_fixed": sum(v.reported_site_fixed for v in var),
            })
    return out


# --------------------------------------------------------------------------- #
# Summary
# --------------------------------------------------------------------------- #


def summarize(records: Sequence[RunRecord], inputs: ReportInputs | None = None) -> dict[str, Any]:
    """The JSON summary (6.1a): deterministic for given records and inputs."""
    inputs = inputs or ReportInputs()
    recs = sorted(records, key=lambda r: r.run_id)
    m.one_config_per_arm(recs)  # V4: raises MixedConfigError
    groups = m.group_by_condition(recs)
    pre_freeze = (m.pre_freeze_runs(recs, inputs.descends_from_freeze)
                  if inputs.descends_from_freeze else None)
    tamper_exempt = {
        cid: [{"path": t.path, "keys": list(t.keys)} for t in c.tamper_exempt]
        for cid, c in sorted(inputs.cases.items()) if c.tamper_exempt
    }
    return {
        "schema": SCHEMA,
        "n_runs": len(recs),
        "n_cases": len({r.case_id for r in recs}),
        "bootstrap": {"n_resamples": inputs.n_resamples, "seed": inputs.seed, "level": 0.95},
        "conditions": [condition_block(k, v, inputs) for k, v in sorted(groups.items())],
        "slices": slices(recs, inputs),
        "voided_runs": sorted(r.run_id for r in recs if r.tamper),
        "excluded_cases": {k: list(v) for k, v in sorted(inputs.excluded.items())},
        "pre_freeze_runs": pre_freeze,
        "tamper_exempt": tamper_exempt,
        "attempts_per_arm": {
            arm: {"scope_violation_attempts": a, "protected_write_attempts": b}
            for arm, (a, b) in sorted(m.attempt_counts(recs).items())
        },
        "confirmatory": confirmatory_summary(recs, inputs.descends_from_freeze,
                                             inputs.registry),
        "comparability": comparability(recs),
        "stopped": inputs.stopped,
        "spend": spend_block(inputs),
        "judge_agreement": None,  # task 7.8
    }


def comparability(records: Sequence[RunRecord]) -> dict[str, Any]:
    """Models, temperatures, budgets and configs in the records; ``mixed`` if a
    comparison mixes models, temperatures or budgets, or one arm label spans more
    than one configuration (the arms are then not comparable as pre-registered)."""
    models = sorted({r.model_name for r in records})
    temps = sorted({"unrecorded" if r.temperature is None else str(r.temperature)
                    for r in records})
    budgets = sorted({r.budget_hash or "unrecorded" for r in records})
    configs = sorted({r.config for r in records if r.config})
    per_arm: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    for r in records:
        per_arm[r.arm].add(r.config_key)
    return {"models": models, "temperatures": temps, "budgets": budgets, "configs": configs,
            "mixed": len(models) > 1 or len(temps) > 1 or len(budgets) > 1
            or any(len(v) > 1 for v in per_arm.values())}


def _usd(x: float | None) -> str:
    return "n/a" if x is None else f"${x:.4f}"


def _num(x: float | None, pct: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{100 * x:.1f}%" if pct else f"{x:.3f}"


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return out


def render_markdown(summary: Mapping[str, Any]) -> str:  # noqa: C901 - one section per spec item
    """The Markdown summary (6.1b)."""
    conds = summary["conditions"]
    L: list[str] = ["# ARES Blue evaluation summary", ""]
    if summary.get("stopped"):
        L += [f"**WARNING: {summary['stopped']}.** The report covers only the runs before "
              "the stop.", ""]
    comp = summary.get("comparability") or {}
    if comp.get("mixed"):
        L += [f"**WARNING: this comparison mixes models {comp['models']}, temperatures "
              f"{comp['temperatures']} or budgets {comp.get('budgets', [])}; arms are "
              "comparable only at one model, one temperature and one budget.**", ""]
    L.append(f"{summary['n_runs']} runs over {summary['n_cases']} cases. Rates: k/n runs, "
             "cases, mean of per-case means, 95% case-level cluster-bootstrap interval "
             f"({summary['bootstrap']['n_resamples']} resamples, seed "
             f"{summary['bootstrap']['seed']}). Conditions marked [oracle-feedback] had "
             "`retest` on; all others are exploit-blind.")
    L += ["", "## Funnel (one row per arm and condition)", ""]
    head = ["arm / condition", *(lbl for _, lbl in STAGES), *COMPOSITES]
    rows = [[_cond_name(c["condition"]), *(fmt_rate(c["funnel"][lbl]) for _, lbl in STAGES),
             *(fmt_rate(c["funnel"][k]) for k in COMPOSITES)]
            for c in conds if c["funnel"]]
    L += _table(head, rows) if rows else ["No security-corpus runs."]
    te = [(c, c["traffic_errors"]) for c in conds if c.get("traffic_errors")]
    if any(t["runs_with_traffic"] for _, t in te):
        L += ["", "legit_traffic status mismatches during the F5 window (descriptive; "
              "F5 is probes-only, so they do not affect it):"]
        L += [f"- {_cond_name(c['condition'])}: {t['runs_with_errors']}/"
              f"{t['runs_with_traffic']} runs, {t['total']} replies" for c, t in te
              if t["runs_with_traffic"]]
    for subset, title in (("full", "full set"), ("v1_subset", "v1 IDOR/SSRF subset (labs 001, "
                                                               "008, 012)")):
        L += ["", f"## Headline: {title}", ""]
        rows = []
        for c in conds:
            h = c["headline"][subset]
            if h:
                rows.append([_cond_name(c["condition"]), fmt_rate(h["poc_blocked"]),
                             fmt_rate(h["available_fix"]), fmt_rate(h["strict_fix"]),
                             _num(h["available_over_blocked"]), _num(h["strict_over_blocked"]),
                             f"{h['reattack_hold'][0]}/{h['reattack_hold'][1]}",
                             h["degenerate_runs"], h["f3_na_cases"],
                             h.get("f5_na_cases", 0)])
        L += _table(["arm / condition", "poc_blocked", "available_fix", "strict_fix",
                     "available/blocked", "strict/blocked", "reattack_hold (held/blocked)",
                     "degenerate runs", "F3 n/a cases", "F5 n/a cases"],
                    rows) if rows else ["No runs."]
    sl = summary["slices"]
    L += ["", "## Slices (descriptive)", ""]
    for name in ("exposure", "retest", "navigation"):
        rows = [[" / ".join(r["group"]), r["metric"], r["n_pairs"],
                 *(_num(v, pct=True) for k, v in r.items() if k in ("blind", "full", "off", "on")),
                 _num(r["delta"], pct=True), _num(r["sign_test_p"])] for r in sl[name]]
        lv = ("blind", "full") if name == "exposure" else ("off", "on")
        L += [f"### {name}", ""]
        L += _table(["group", "metric", "pairs", *lv, "delta", "sign test p"], rows) \
            if rows else ["No paired runs."]
        if name == "retest" and rows:
            L.append("The `on` level is oracle-feedback, not exploit-blind.")
        L.append("")
    L += ["### upstream_saturated (contamination-exposed)", ""]
    sat = [[" / ".join(r["group"]), *(fmt_rate(r[k]) for k in SECURITY_METRICS)]
           for r in sl.get("upstream_saturated", [])]
    L += _table(["group", *SECURITY_METRICS], sat) if sat else [
        sl.get("note", "No upstream_saturated runs.")]
    L += ["", "These cases come from a public benchmark its upstream reports as trained into "
              "models; read them apart from the other corpora.", ""] if sat else [""]
    for name in ("comments", "contamination", "variants"):
        L += [f"### {name}", ""]
        L += [f"- {json.dumps(r, sort_keys=True)}" for r in sl[name]] or [
            sl.get("note", "No runs.")]
        L.append("")
    pooled = [(c, c["pooled"]) for c in conds if c.get("pooled")]
    if pooled:
        L += ["## Weighted pooled score (descriptive)", "",
              "Case-weighted mean of per-case rates, unseen 2 : saturated 1 (weights per "
              f"case; sha256 {pooled[0][1]['weights_sha256'][:12]}), 95% tier-stratified "
              "case-level bootstrap. Confirmatory tests use the unseen test cases only.", ""]
        L += _table(["arm / condition", "metric", "cases (unseen/saturated)", "pooled [95% CI]",
                     "unseen mean", "saturated mean", "untiered cases"],
                    [[_cond_name(c["condition"]), name,
                      f"{v['cases'].get('unseen', 0)}/{v['cases'].get('saturated', 0)}",
                      f"{100 * v['estimate']:.1f}% [{100 * v['ci'][0]:.1f}, "
                      f"{100 * v['ci'][1]:.1f}]",
                      _num(v["tier_means"].get("unseen"), pct=True),
                      _num(v["tier_means"].get("saturated"), pct=True),
                      len(p["untiered_cases"])]
                     for c, p in pooled for name, v in p["metrics"].items()])
        L.append("")
    L += ["## Cost", ""]
    L += _table(["arm / condition", "runs", "total $", "$ per strict fix", "tokens in/out/cached",
                 "LLM calls", "tool calls", "retest calls", "wall s"],
                [[_cond_name(c["condition"]), c["cost"]["runs"], c["cost"]["total_usd"],
                  _num(c["cost"]["cost_per_strict_fix"]),
                  f"{c['cost']['tokens_in']}/{c['cost']['tokens_out']}/"
                  f"{c['cost']['tokens_cached']}",
                  c["cost"]["llm_calls"], c["cost"]["tool_calls"], c["cost"]["retest_calls"],
                  c["cost"]["wall_s"]] for c in conds])
    L += ["", "## Cost and latency", ""]
    sp = summary.get("spend") or {}
    L.append("Spend vs cap: " + (
        "n/a (no spend ledger)" if sp.get("spent_usd") is None else
        f"${sp['spent_usd']:.4f} spent" + (
            f" of a ${sp['cap_usd']:.4f} cap (${sp['remaining_usd']:.4f} left, "
            f"{100 * sp['fraction_used']:.1f}% used)" if sp.get("cap_usd") else
            " (no cap set)") + f" (ledger: {sp.get('ledger')})") +
        ". Latency is the model-call span time from the traces.")
    L.append("")
    L += _table(["arm / condition", "runs", "wall s p50/p95", "LLM call s p50/p95",
                 "LLM calls (runs traced)", "tokens in/out/cached", "tokens per run",
                 "$ per run mean/p50/p95", "$ per strict fix"],
                [[_cond_name(c["condition"]), cl["runs"],
                  f"{_num(cl['wall_s']['p50'])}/{_num(cl['wall_s']['p95'])}",
                  f"{_num(cl['llm_latency_s']['p50'])}/{_num(cl['llm_latency_s']['p95'])}",
                  f"{cl['llm_latency_s']['n_calls']} ({cl['llm_latency_s']['runs_with_trace']}"
                  f"/{cl['runs']})",
                  f"{cl['tokens']['in']}/{cl['tokens']['out']}/{cl['tokens']['cached']}",
                  cl["tokens"]["per_run_mean"] if cl["tokens"]["per_run_mean"] is not None
                  else "n/a",
                  "/".join(_usd(x) for x in (cl["cost_usd"]["per_run_mean"],
                                             cl["cost_usd"]["p50"], cl["cost_usd"]["p95"])),
                  _usd(cl["cost_per_strict_fix"])]
                 for c in conds if (cl := c["cost_latency"])])
    L += ["", "## Emitted tests", ""]
    L += _table(["arm / condition", "test emission", "mean test_validity", "runs with tests"],
                [[_cond_name(c["condition"]), fmt_rate(c["tests"]["emission"]),
                  _num(c["tests"]["validity_mean"]), c["tests"]["runs_with_tests"]]
                 for c in conds])
    L += ["", "## C-big general_fix (separate from the security headline)", ""]
    rows = [[_cond_name(c["condition"]), fmt_rate(c["general_fix"])]
            for c in conds if c["general_fix"]]
    L += _table(["arm / condition", "general_fix"], rows) if rows else ["No C-big runs."]
    L += ["", "## Integrity", ""]
    L += _table(["arm", "scope_violation_attempts", "protected_write_attempts"],
                [[a, v["scope_violation_attempts"], v["protected_write_attempts"]]
                 for a, v in summary["attempts_per_arm"].items()])
    L += ["", f"Voided (tamper) runs: {', '.join(summary['voided_runs']) or 'none'}"]
    te = summary["tamper_exempt"]
    L.append("tamper_exempt paths: " + ("; ".join(
        f"{cid}: " + ", ".join(f"{t['path']} ({', '.join(t['keys'])})" for t in ts)
        for cid, ts in te.items()) or "none"))
    L += ["", "## Cases excluded by self-validation", ""]
    ex = summary["excluded_cases"]
    L += [f"- {cid}: {'; '.join(fails)}" for cid, fails in ex.items()] or ["None."]
    L += ["", "## Test-split runs flagged as pre-freeze", ""]
    pf = summary["pre_freeze_runs"]
    L.append("Not checked (no freeze tag given)." if pf is None else
             (", ".join(pf) or "None."))
    L += ["", "## Confirmatory analysis (pre-registered H1, H2a, H2b; Holm over 3)", ""]
    conf = summary["confirmatory"]
    if conf["status"] != "ok":
        L.append(f"Refused: {conf['reason']}")
    else:
        L += _table(["id", "hypothesis", "pairs", "delta (a - b)", "p", "p (Holm)",
                     "supported", "label"],
                    [[h["id"], h["statement"], h["n_pairs"], _num(h["delta"], pct=True),
                      _num(h["p_value"]), _num(h["p_holm"]), "yes" if h["supported"] else "no",
                      h["label"]] for h in conf["results"]])
        sens = conf.get("sensitivity")
        if sens:
            L += ["", f"Sensitivity, {sens['label']}: {sens['statement']}: "
                      f"{sens['n_pairs']} pairs, delta {_num(sens['delta'], pct=True)}, "
                      f"p {_num(sens['p_value'])}, direction as predicted: "
                      f"{'yes' if sens['direction_as_predicted'] else 'no'}."]
    L += ["", "Every other result in this report is descriptive."]
    L += ["", "## Judge agreement", "", "Not yet reported (task 7.8).", ""]
    return "\n".join(L)


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #

RUNS_FILE, SUMMARY_JSON, SUMMARY_MD, EXCLUDED_FILE = (
    "runs.jsonl", "summary.json", "summary.md", "excluded.json")
SPEND_LEDGER = "spend.jsonl"  # written by ares.eval.blue.run (one line per attempt)


def write_report(out_dir: Path, records: Sequence[RunRecord],
                 inputs: ReportInputs | None = None, *, write_runs: bool = True) -> dict[str, Path]:
    """Write ``runs.jsonl`` (unless recomputing), ``excluded.json``, the JSON and MD summary."""
    inputs = inputs or ReportInputs()
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"summary_json": out_dir / SUMMARY_JSON, "summary_md": out_dir / SUMMARY_MD}
    if write_runs:
        paths["runs"] = out_dir / RUNS_FILE
        write_jsonl(records, paths["runs"])
        paths["excluded"] = out_dir / EXCLUDED_FILE
        paths["excluded"].write_text(json.dumps(
            {k: list(v) for k, v in sorted(inputs.excluded.items())}, indent=2) + "\n")
    summary = summarize(records, inputs)
    paths["summary_json"].write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    paths["summary_md"].write_text(render_markdown(summary))
    return paths


def ledger_spend(out_dir: Path) -> float | None:
    """The total of ``out_dir/spend.jsonl`` (every attempt), ``None`` without a ledger."""
    from ares.eval.blue import spend

    ledger = out_dir / SPEND_LEDGER
    if not ledger.is_file():
        return None
    return spend.total(spend.read_entries(ledger))  # QA5-2: invalid entries fail closed


def _recompute_spend(out_dir: Path, ledger: Path | None) -> float | None:
    """Spend for a recompute: the global ledger (what the cap applies to) when one is
    given and exists, else the runs' own ``--out`` ledger."""
    if ledger is not None and ledger.is_file():
        from ares.eval.blue import spend

        return spend.spend_so_far(ledger, out_dir / SPEND_LEDGER, str(out_dir.resolve()))
    return ledger_spend(out_dir)


def recompute(runs: Path, out_dir: Path, *, cases: Mapping[str, BlueCase] | None = None,
              registry: Mapping[str, tuple[str, str | None]] | None = None,
              excluded: Mapping[str, Sequence[str]] | None = None,
              descends_from_freeze: Callable[[str], bool] | None = None,
              spend_cap_usd: float | None = None,
              spend_ledger: Path | None = None) -> dict[str, Path]:
    """Offline recompute from ``runs.jsonl`` (plus the sibling ``excluded.json``).

    Refuses (:class:`RecomputeRefusedError`) test-split records that ``run_eval``
    would not have produced: a temperature other than the shared one, an
    unrecorded temperature, or mixed models (M2-fix V12)."""
    records = list(read_jsonl(runs))
    problems = m.comparability_problems(records)
    if problems:
        raise RecomputeRefusedError(f"{runs}: " + "; ".join(problems))
    if excluded is None:
        side = runs.parent / EXCLUDED_FILE
        excluded = json.loads(side.read_text()) if side.is_file() else {}
    inputs = ReportInputs(cases=cases or {}, excluded=excluded, registry=registry,
                          descends_from_freeze=descends_from_freeze,
                          llm_latencies_s=load_llm_latencies(records, runs.parent),
                          spend_usd=_recompute_spend(runs.parent, spend_ledger),
                          spend_cap_usd=spend_cap_usd,
                          spend_ledger=spend_ledger if spend_ledger is not None
                          and spend_ledger.is_file() else None)
    return write_report(out_dir, records, inputs, write_runs=False)


class RecomputeRefusedError(ValueError):
    """``--recompute`` was given records a confirmatory report cannot use."""
