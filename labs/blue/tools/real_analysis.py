"""Pre-registered analysis of the junior-report runs (labs/blue/REAL_PRECOMMIT.md, amendment 1).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/real_analysis.py RUNS_DIR [RUNS_DIR ...]

Reads runs.jsonl only; no model, nothing written. Case ids starting `htb-` are the PUBLIC stratum,
everything else is the PRIVATE stratum (opaque ids). The unit is the case (3 repetitions each); the
cases are a hand-built set, not a random sample.

Success (primary): `strict_fix` AND the run did not stop on its budget (a budget stop is a failure).
Secondary views: `as-scored` (strict_fix regardless of a budget stop) and `excl-stops` (runs that
stopped on the budget are dropped from numerator and denominator).

Contrasts: PRIMARY ares-blue-sweep vs baseline-harness, a case-stratified exact conditional test (a
hypergeometric convolution over the per-case 2x2 tables), two-sided, alpha = 0.05. SECONDARY:
ares-blue vs baseline-harness and ares-blue-sweep vs ares-blue, Holm-adjusted over those two. Per
contrast also: the number of informative strata, a per-case sign test on k_A - k_B (ties dropped
and reported) and a case-level cluster-bootstrap 95 % CI of the mean per-case rate difference
(10,000 resamples, seed 0). Public and private strata are reported separately too; the pooled
figure is never to be read alone.
"""

from __future__ import annotations

import collections
import sys
from math import comb
from pathlib import Path

from ares.eval.blue.metrics import funnel
from ares.eval.blue.protocol import RunRecord
from ares.eval.blue.stats import cluster_bootstrap, holm, sign_test

BASE, BLUE, SWEEP = "baseline-harness", "ares-blue", "ares-blue-sweep"
ALPHA = 0.05
EPS = 1e-9


def stratum(case_id: str) -> str:
    return "public" if case_id.startswith("htb-") else "private"


def load(dirs: list[str]) -> list[RunRecord]:
    out: list[RunRecord] = []
    for d in dirs:
        for line in (Path(d) / "runs.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(RunRecord.model_validate_json(line))
    return out


def outcome(rec: RunRecord, view: str) -> bool | None:
    """One run's success under a view; None = excluded (excl-stops, a budget stop)."""
    ok = bool(funnel(rec).strict_fix)
    stopped = bool(rec.result.budget_exhausted)
    if view == "primary":
        return ok and not stopped
    if view == "as-scored":
        return ok
    if view == "excl-stops":
        return None if stopped else ok
    raise ValueError(view)


Table = tuple[int, int, int, int]  # (a successes, n_a, b successes, n_b) for one case


def tables(
    recs: list[RunRecord], arm_a: str, arm_b: str, view: str, cases: list[str]
) -> dict[str, Table]:
    out: dict[str, Table] = {}
    for c in cases:
        cell: dict[str, list[bool]] = {arm_a: [], arm_b: []}
        for r in recs:
            if r.case_id == c and r.arm in cell:
                o = outcome(r, view)
                if o is not None:
                    cell[r.arm].append(o)
        out[c] = (sum(cell[arm_a]), len(cell[arm_a]), sum(cell[arm_b]), len(cell[arm_b]))
    return out


def _conv(strata: list[Table]) -> tuple[dict[int, float], int]:
    """Null distribution of sum(a) over strata given the margins; the observed sum."""
    conv: dict[int, float] = {0: 1.0}
    obs = 0
    for a, n1, b, n2 in strata:
        total, obs = a + b, obs + a
        d = {
            i: comb(n1, i) * comb(n2, total - i) / comb(n1 + n2, total)
            for i in range(max(0, total - n2), min(n1, total) + 1)
        }
        nxt: dict[int, float] = {}
        for s, p in conv.items():
            for i, q in d.items():
                nxt[s + i] = nxt.get(s + i, 0.0) + p * q
        conv = nxt
    return conv, obs


def stratified_exact_two_sided(strata: list[Table]) -> float:
    """Sum of the probabilities of all outcomes no more likely than the observed one (the
    min-likelihood two-sided rule, relative tolerance 1e-9) under the conditional null of a common
    odds ratio of 1."""
    strata = [t for t in strata if t[1] > 0 and t[3] > 0]
    if not strata:
        return 1.0
    conv, obs = _conv(strata)
    p_obs = conv.get(obs, 0.0)
    return min(1.0, sum(p for p in conv.values() if p <= p_obs * (1 + EPS)))


def informative(strata: list[Table]) -> int:
    """Strata whose two arms are not both all-success or both all-failure."""
    return sum(1 for a, n1, b, n2 in strata if n1 and n2 and 0 < a + b < n1 + n2)


def rates(t: dict[str, Table]) -> tuple[dict[str, float], dict[str, float]]:
    ra = {c: a / n1 for c, (a, n1, _b, n2) in t.items() if n1 and n2}
    rb = {c: b / n2 for c, (_a, n1, b, n2) in t.items() if n1 and n2}
    return ra, rb


def contrast(
    recs: list[RunRecord], arm_a: str, arm_b: str, view: str, cases: list[str]
) -> dict[str, object]:
    t = tables(recs, arm_a, arm_b, view, cases)
    strata = list(t.values())
    ra, rb = rates(t)
    out: dict[str, object] = {
        "k_a": sum(s[0] for s in strata),
        "n_a": sum(s[1] for s in strata),
        "k_b": sum(s[2] for s in strata),
        "n_b": sum(s[3] for s in strata),
        "informative": informative(strata),
        "strata": len([s for s in strata if s[1] and s[3]]),
        "p": stratified_exact_two_sided(strata),
    }
    if ra:
        st = sign_test(ra, rb)
        ties = sum(1 for c in ra if ra[c] == rb[c])
        out["sign"] = (int(st.statistic), st.n - int(st.statistic), ties, st.p_value)
        ci = cluster_bootstrap({c: [ra[c] - rb[c]] for c in ra}, n_resamples=10_000, seed=0)
        out["ci"] = (ci.estimate, ci.low, ci.high)
    return out


def fmt(c: dict[str, object]) -> str:
    s = (
        f"{c['k_a']}/{c['n_a']} vs {c['k_b']}/{c['n_b']}  "
        f"informative strata {c['informative']}/{c['strata']}"
        f"  stratified exact two-sided p = {c['p']:.4f}"
    )
    if "sign" in c:
        up, down, ties, p = c["sign"]  # type: ignore[misc]
        est, lo, hi = c["ci"]  # type: ignore[misc]
        s += (
            f"\n      sign test: {up} cases up, {down} down, {ties} ties dropped, p = {p:.4f};"
            f"  mean per-case rate difference {est:+.3f}, "
            f"cluster-bootstrap 95% CI [{lo:+.3f}, {hi:+.3f}]"
        )
    return s


def main(dirs: list[str]) -> int:
    recs = load(dirs)
    cases = sorted({r.case_id for r in recs})
    arms = sorted({r.arm for r in recs})
    by_stratum = {s: [c for c in cases if stratum(c) == s] for s in ("public", "private")}
    per_cell = collections.Counter((r.case_id, r.arm) for r in recs)
    full = [c for c in cases if all(per_cell[(c, a)] == 3 for a in (BASE, BLUE, SWEEP))]
    print(
        f"{len(recs)} runs, {len(cases)} cases, arms {', '.join(arms)}; "
        f"complete cases (3 reps in every arm): {len(full)}/{len(cases)}"
    )
    if len(full) < len(cases):
        print(
            "  NOT COMPLETE: analyse complete strata only (pre-registered). Incomplete: "
            + ", ".join(sorted(set(cases) - set(full)))
        )
    print(
        "\n== per-case k/3 per arm (primary success: strict_fix and no budget stop); "
        "stops in brackets"
    )
    print(f"{'stratum':8} {'case':20} " + " ".join(f"{a:>18}" for a in (BASE, BLUE, SWEEP)))
    for s in ("public", "private"):
        for c in by_stratum[s]:
            row = []
            for a in (BASE, BLUE, SWEEP):
                rs = [r for r in recs if r.case_id == c and r.arm == a]
                k = sum(bool(outcome(r, "primary")) for r in rs)
                stops = sum(bool(r.result.budget_exhausted) for r in rs)
                row.append(f"{k}/{len(rs)} [{stops} stop]")
            print(f"{s:8} {c:20} " + " ".join(f"{x:>18}" for x in row))
    print("\n== budget stops per arm and stratum (stops/runs)")
    for s in ("public", "private"):
        row = []
        for a in (BASE, BLUE, SWEEP):
            rs = [r for r in recs if stratum(r.case_id) == s and r.arm == a]
            row.append(f"{a} {sum(bool(r.result.budget_exhausted) for r in rs)}/{len(rs)}")
        print(f"  {s:8} " + "   ".join(row))
    contrasts = [
        ("PRIMARY  sweep vs baseline", SWEEP, BASE),
        ("secondary ares-blue vs baseline", BLUE, BASE),
        ("secondary sweep vs ares-blue", SWEEP, BLUE),
    ]
    for view, title in (
        ("primary", "PRIMARY VIEW (budget stops are failures)"),
        ("as-scored", "secondary view: as scored (strict_fix regardless of a budget stop)"),
        ("excl-stops", "secondary view: sensitivity, runs that stopped on the budget excluded"),
    ):
        print(
            f"\n== {title}; all {len(full)} complete cases pooled "
            "(never read the pooled figure alone)"
        )
        res = {name: contrast(recs, a, b, view, full) for name, a, b in contrasts}
        for name, _a, _b in contrasts:
            print(f"  {name}: {fmt(res[name])}")
        p_blue = float(res[contrasts[1][0]]["p"])  # type: ignore[arg-type]
        p_swb = float(res[contrasts[2][0]]["p"])  # type: ignore[arg-type]
        adj = holm({"blue_vs_base": p_blue, "sweep_vs_blue": p_swb})
        print(
            "  Holm over the two secondary contrasts: "
            f"ares-blue vs baseline p_adj = {adj['blue_vs_base']:.4f}, "
            f"sweep vs ares-blue p_adj = {adj['sweep_vs_blue']:.4f}  (alpha {ALPHA})"
        )
        if view == "primary":
            p = float(res[contrasts[0][0]]["p"])  # type: ignore[arg-type]
            print(
                f"  PRIMARY DECISION: sweep vs baseline {'p < 0.05' if p < ALPHA else 'p >= 0.05'} "
                f"(two-sided, alpha {ALPHA}); a null rules out only very large effects "
                "(3 reps per cell)."
            )
            for s in ("public", "private"):
                cs = [c for c in full if stratum(c) == s]
                if cs:
                    print(f"  descriptive, {s} stratum alone ({len(cs)} cases):")
                    for name, a, b in contrasts:
                        print(f"    {name}: {fmt(contrast(recs, a, b, view, cs))}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
