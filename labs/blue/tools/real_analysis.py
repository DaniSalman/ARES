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
import json
import sys
from collections.abc import Callable
from math import comb
from pathlib import Path
from typing import Any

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
    recs: list[RunRecord], arm_a: str, arm_b: str, view: str, cases: list[str],
    outcome_fn: Callable[[RunRecord, str], bool | None] | None = None,
) -> dict[str, Table]:
    out: dict[str, Table] = {}
    judge = outcome_fn or outcome
    for c in cases:
        cell: dict[str, list[bool]] = {arm_a: [], arm_b: []}
        for r in recs:
            if r.case_id == c and r.arm in cell:
                o = judge(r, view)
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
    recs: list[RunRecord], arm_a: str, arm_b: str, view: str, cases: list[str],
    outcome_fn: Callable[[RunRecord, str], bool | None] | None = None,
) -> dict[str, object]:
    t = tables(recs, arm_a, arm_b, view, cases, outcome_fn)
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





# --------------------------------------------------------------------------------------------
# Parametrised analysis (openspec add-blue-v2-budget-efficiency, design §10.3 items 1 and 4-6)
#
# `analyse(recs, spec, ...)` runs the same case-stratified exact conditional test, sign test and
# cluster bootstrap for ANY study spec: the arms, the primary and secondary contrasts (Holm over
# the secondary family), the strata, the minimum case count and the success definition are
# parameters. `REAL_JR` reproduces this tool's original analysis (see `main`); `V2` is the v2
# study's pre-registered one. Reads run records and the sidecar only; no model, nothing written.
# --------------------------------------------------------------------------------------------

Sidecar = dict[str, dict[str, Any]]
Judge = Callable[[RunRecord, str], "bool | None"]


class IncompleteLogError(RuntimeError):
    """A cell of the run log is missing (an arm has fewer repetitions than another in a
    case): the report is refused rather than analysed around the hole."""


class MissingSidecarError(RuntimeError):
    """The v2 study's run-stats sidecar (``v2_runstats.jsonl``) is missing, or lacks a row for
    a run: the limit that ended a run cannot be derived, and the arm's own ``budget_exhausted``
    flag is NOT a substitute (it is the REAL-JR signal the v2 study replaced)."""


def limit_kind_of(rec: RunRecord, sidecar: Sidecar | None, *, required: bool = False
                  ) -> str | None:
    """The limit that ended the run: the evaluator's derived kind (sidecar) when present,
    else REAL-JR's only signal, the arm's own `budget_exhausted` ("budget"). With ``required``
    (the v2 study) a run without a sidecar row is an error, never that fallback."""
    row = (sidecar or {}).get(rec.run_id)
    if row is not None:
        return row.get("limit_kind") or None
    if required:
        raise MissingSidecarError(f"no v2_runstats.jsonl row for run {rec.run_id}")
    return "budget" if rec.result.budget_exhausted else None


def v2_outcome_for(sidecar: Sidecar | None) -> Judge:
    """The v2 success definition by view (a run without a sidecar row raises
    :class:`MissingSidecarError`). PRIMARY `held-diff`: `strict_fix` of the delivered
    diff, whether the model submitted or a limit ended the run, identically for every arm.
    `limit-stop-as-failure` (the REAL-JR rule, labelled): a run ended by a limit is a failure.
    `excl-limit-stops`: runs ended by a limit are dropped."""
    def judge(rec: RunRecord, view: str) -> bool | None:
        ok = bool(funnel(rec).strict_fix)
        stopped = limit_kind_of(rec, sidecar, required=True) is not None
        if view == "held-diff":
            return ok
        if view == "limit-stop-as-failure":
            return ok and not stopped
        if view == "excl-limit-stops":
            return None if stopped else ok
        raise ValueError(view)

    return judge


class StudySpec:
    """What an analysis is parametrised by (a plain class, not a dataclass: this tool is also
    loaded by file path, where a dataclass cannot resolve its own module)."""

    def __init__(
        self, name: str, arms: tuple[str, ...], primary: tuple[str, str],
        secondary: tuple[tuple[str, str], ...],
        descriptive: tuple[tuple[str, str], ...] = (),
        views: tuple[str, ...] = ("primary",), view_titles: dict[str, str] | None = None,
        reps: int = 3, min_cases: int = 12,
        stratum_of: Callable[[str], str] = stratum,
        strata: tuple[str, ...] = ("public", "private"),
        judge: Callable[[Sidecar | None], Judge] | None = None, alpha: float = ALPHA,
        requires_sidecar: bool = False,
    ) -> None:
        self.name, self.arms = name, arms
        self.primary = primary  # (arm A, arm B): A is the arm the claim is about
        self.secondary = secondary  # Holm over this family
        self.descriptive = descriptive  # no test is claimed on these
        self.views = views  # the first is the primary view
        self.view_titles = view_titles or {}
        self.reps, self.min_cases = reps, min_cases
        self.stratum_of, self.strata = stratum_of, strata
        self.judge = judge  # None: this module's `outcome`
        self.alpha = alpha
        self.requires_sidecar = requires_sidecar  # a run without a sidecar row is an error


REAL_JR = StudySpec(
    name="REAL-JR", arms=(BASE, BLUE, SWEEP), primary=(SWEEP, BASE),
    secondary=((BLUE, BASE), (SWEEP, BLUE)),
    views=("primary", "as-scored", "excl-stops"), min_cases=1)

V2_BASE, V2_BLUE, V2_SWEEP_FROZEN = BASE, BLUE, SWEEP
V2_PLAIN, V2_SWEEP = "ares-blue-v2", "ares-blue-v2-sweep"
V2 = StudySpec(
    name="v2", arms=(V2_BASE, V2_BLUE, V2_SWEEP_FROZEN, V2_PLAIN, V2_SWEEP),
    primary=(V2_SWEEP, V2_BASE),
    # the design effect at an identical budget; v2 vs baseline; v2 vs the frozen ares-blue
    secondary=((V2_SWEEP, V2_SWEEP_FROZEN), (V2_PLAIN, V2_BASE), (V2_PLAIN, V2_BLUE)),
    descriptive=((V2_SWEEP_FROZEN, V2_BASE), (V2_SWEEP, V2_PLAIN)),
    views=("held-diff", "limit-stop-as-failure", "excl-limit-stops"),
    view_titles={"held-diff": "PRIMARY: strict_fix of the delivered (held) diff",
                 "limit-stop-as-failure": "labelled view: a run ended by a limit is a failure "
                                          "(the REAL-JR rule)",
                 "excl-limit-stops": "labelled view: runs ended by a limit are dropped"},
    judge=v2_outcome_for, min_cases=12, requires_sidecar=True)


def check_sidecar(recs: list[RunRecord], sidecar: Sidecar | None) -> None:
    """Every run needs a row in the run-stats sidecar (the evaluator writes one per run for every
    arm alike). Raises :class:`MissingSidecarError` naming how many are missing."""
    missing = [r.run_id for r in recs if r.run_id not in (sidecar or {})]
    if not missing:
        return
    what = ("no v2_runstats.jsonl was found in the run directories" if not sidecar else
            f"{len(missing)} of {len(recs)} run(s) have no row in v2_runstats.jsonl "
            f"(first: {missing[0]})")
    raise MissingSidecarError(
        f"{what}: the v2 analysis derives each run's limit from the evaluator's sidecar and does "
        "not fall back to the arm's own budget flag; re-run the study with --runstats")


def complete_cases(recs: list[RunRecord], spec: StudySpec, planned: list[str] | None = None
                   ) -> tuple[list[str], dict[str, str]]:
    """``(complete cases, {incomplete case: why})``. Refuses (:class:`IncompleteLogError`) when
    arms of one case differ in their number of runs (a missing cell, not a spend stop: the
    run order interleaves arms, so a stop leaves every arm the same cells). A case whose arms
    ALL have fewer than ``spec.reps`` runs is incomplete (excluded and listed); a case in
    ``planned`` with no run at all is listed too."""
    count = collections.Counter((r.case_id, r.arm) for r in recs)
    cases = sorted({r.case_id for r in recs})
    complete: list[str] = []
    incomplete: dict[str, str] = {}
    for c in cases:
        per = {a: count[(c, a)] for a in spec.arms}
        if len(set(per.values())) > 1:
            raise IncompleteLogError(
                f"case {c}: uneven runs per arm {per} (a missing cell): refusing to report")
        n = next(iter(per.values()))
        if n == spec.reps:
            complete.append(c)
        else:
            incomplete[c] = f"{n} of {spec.reps} repetitions in every arm"
    for c in planned or ():
        if c not in cases:
            incomplete[c] = "no runs in the log"
    return complete, incomplete


def _direction_favours(c: dict[str, object]) -> bool:
    est = c.get("ci")
    if est:
        return float(est[0]) > 0  # type: ignore[index]
    return int(c["k_a"]) * int(c["n_b"]) > int(c["k_b"]) * int(c["n_a"])  # type: ignore[call-overload]


def analyse(recs: list[RunRecord], spec: StudySpec, *, sidecar: Sidecar | None = None,
            planned: list[str] | None = None) -> dict[str, Any]:
    """The full pre-registered analysis of ``recs`` under ``spec`` (a data structure;
    :func:`render` prints it). Raises :class:`IncompleteLogError` on a missing cell."""
    recs = [r for r in recs if r.arm in spec.arms]
    if spec.requires_sidecar:
        check_sidecar(recs, sidecar)
    cases, incomplete = complete_cases(recs, spec, planned)
    judge: Judge = spec.judge(sidecar) if spec.judge is not None else outcome
    descriptive = len(cases) < spec.min_cases
    out: dict[str, Any] = {
        "spec": spec.name, "arms": spec.arms, "cases": cases, "incomplete": incomplete,
        "n_cases": len(cases), "min_cases": spec.min_cases, "descriptive": descriptive,
        "views": {}, "strata": {s: [c for c in cases if spec.stratum_of(c) == s]
                                for s in spec.strata}}
    for view in spec.views:
        res = {f"{a} vs {b}": contrast(recs, a, b, view, cases, judge)
               for a, b in (spec.primary, *spec.secondary, *spec.descriptive)}
        fam = {f"{a} vs {b}": float(res[f"{a} vs {b}"]["p"])  # type: ignore[arg-type]
               for a, b in spec.secondary}
        adj = holm(fam) if fam else {}
        out["views"][view] = {"contrasts": res, "holm": adj}
    primary_view = spec.views[0]
    pc = out["views"][primary_view]["contrasts"][f"{spec.primary[0]} vs {spec.primary[1]}"]
    p = float(pc["p"])
    favours = _direction_favours(pc)
    claim = (not descriptive) and p < spec.alpha and favours
    out["decision"] = {
        "claim": claim, "p": p, "direction_favours_primary_arm": favours,
        "reason": ("a descriptive study: fewer than "
                   f"{spec.min_cases} complete cases, no claim" if descriptive else
                   "the primary test rejects and the direction favours "
                   f"{spec.primary[0]}" if claim else
                   "the primary test rejects but the direction favours "
                   f"{spec.primary[1]}: no claim" if p < spec.alpha else
                   "the primary test does not reject: no claim")}
    shares: dict[str, dict[str, Any]] = {}
    for a in spec.arms:
        rs = [r for r in recs if r.arm == a and r.case_id in cases]
        kinds = collections.Counter(
            k for r in rs if (k := limit_kind_of(r, sidecar, required=spec.requires_sidecar)))
        shares[a] = {"runs": len(rs), "by_kind": dict(kinds),
                     "share": (sum(kinds.values()) / len(rs)) if rs else 0.0}
    out["limit_shares"] = shares
    out["disagreements"] = [
        (rid, row.get("arm", ""), row["disagreement"]) for rid, row in (sidecar or {}).items()
        if row.get("disagreement")]
    return out


def render(rep: dict[str, Any], spec: StudySpec) -> str:
    lines = [f"{spec.name}: {rep['n_cases']} complete cases, arms {', '.join(spec.arms)}"]
    if rep["incomplete"]:
        lines.append("  INCOMPLETE (excluded): " + "; ".join(
            f"{c} ({why})" for c, why in sorted(rep["incomplete"].items())))
    if rep["descriptive"]:
        lines.append(f"  DESCRIPTIVE: fewer than {rep['min_cases']} complete cases; no claim "
                     "will be made")
    for view in spec.views:
        title = spec.view_titles.get(view, view)
        lines.append(f"\n== {title}; all {rep['n_cases']} complete cases pooled (never read "
                     "the pooled figure alone)")
        block = rep["views"][view]
        labels = [(f"{spec.primary[0]} vs {spec.primary[1]}", "PRIMARY"),
                  *((f"{a} vs {b}", "secondary") for a, b in spec.secondary),
                  *((f"{a} vs {b}", "descriptive") for a, b in spec.descriptive)]
        for label, role in labels:
            tag = {"PRIMARY": "PRIMARY  ", "secondary": "secondary ",
                   "descriptive": "descriptive "}[role]
            note = ""
            if role == "secondary" and block["holm"]:
                note = f"  [Holm p_adj = {block['holm'][label]:.4f}]"
            if role == "secondary" and label.startswith(f"{V2_SWEEP} vs {V2_SWEEP_FROZEN}"):
                note += "  (the design effect at an identical budget)"
            lines.append(f"  {tag}{label}: {fmt(block['contrasts'][label])}{note}")
    d = rep["decision"]
    lines.append(f"\n  CLAIM DECISION: {'CLAIM' if d['claim'] else 'NO CLAIM'} (primary p = "
                 f"{d['p']:.4f}, two-sided, alpha {spec.alpha}): {d['reason']}")
    lines.append("\n== runs ended by a limit, per arm (share and kind)")
    for a, s in rep["limit_shares"].items():
        lines.append(f"  {a}: {sum(s['by_kind'].values())}/{s['runs']} "
                     f"({s['share']:.0%}) {s['by_kind']}")
    if rep["disagreements"]:
        lines.append("\n== arm flag vs derived limit: disagreements")
        lines += [f"  {rid} [{arm}]: {why}" for rid, arm, why in rep["disagreements"]]
    return "\n".join(lines)


def load_sidecar(dirs: list[str]) -> Sidecar:
    out: Sidecar = {}
    for d in dirs:
        f = Path(d) / "v2_runstats.jsonl"
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    out[str(row["run_id"])] = row
    return out


def main_v2(dirs: list[str]) -> int:
    """The v2 study's analysis: ``real_analysis.py --v2 RUNS_DIR [RUNS_DIR ...]``."""
    recs = load(dirs)
    try:
        rep = analyse(recs, V2, sidecar=load_sidecar(dirs))
    except (IncompleteLogError, MissingSidecarError) as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(render(rep, V2))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--v2"]:
        sys.exit(main_v2(sys.argv[2:]))
    sys.exit(main(sys.argv[1:]))
