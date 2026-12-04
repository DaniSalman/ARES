"""Exact decision statistics for a GAP round (descriptive helper; no model, nothing written).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/gap_stats.py eval-out/gap-r4 eval-out/gap-r5

For each arm against the baseline in each run directory: strict_fix k/n, the one-sided exact
Fisher p-value (H1: arm > baseline) and the pre-registered decision (GAP_PRECOMMIT.md, R4
amendment 1): "nominal" = p < 0.05 AND difference >= 5 of 15, "corrected" = p < 0.05/7 AND
difference >= 5 of 15. With two or more directories it also gives the pooled sweep-vs-baseline
test stratified by directory (the exact conditional test, a hypergeometric convolution) and the
Cochran-Mantel-Haenszel common odds ratio.
"""

from __future__ import annotations

import json
import sys
from math import comb
from pathlib import Path

from ares.eval.blue.metrics import funnel
from ares.eval.blue.protocol import RunRecord

ALPHA = 0.05
CORRECTED = 0.05 / 7
MIN_DIFF = 5


def fisher_gt(a: int, n1: int, b: int, n2: int) -> float:
    """P(X >= a): one-sided exact Fisher; a of n1 successes in group 1, b of n2 in group 2."""
    total = a + b
    return sum(comb(n1, i) * comb(n2, total - i)
               for i in range(a, min(n1, total) + 1)) / comb(n1 + n2, total)


def counts(path: Path) -> dict[str, tuple[int, int]]:
    lines = (path / "runs.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    out: dict[str, list[int]] = {}
    for r in rows:
        ok = bool(funnel(RunRecord.model_validate(r)).strict_fix)
        k, n = out.setdefault(r["arm"], [0, 0])
        out[r["arm"]] = [k + ok, n + 1]
    return {a: (k, n) for a, (k, n) in out.items()}


def stratified_exact(strata: list[tuple[int, int, int, int]]) -> float:
    """One-sided exact conditional test of a common odds ratio > 1 over 2x2 tables.

    Each stratum is (a, n1, b, n2): arm successes, arm n, baseline successes, baseline n."""
    dists: list[dict[int, float]] = []
    obs = 0
    for a, n1, b, n2 in strata:
        total = a + b
        d = {i: comb(n1, i) * comb(n2, total - i) / comb(n1 + n2, total)
             for i in range(max(0, total - n2), min(n1, total) + 1)}
        dists.append(d)
        obs += a
    conv: dict[int, float] = {0: 1.0}
    for d in dists:
        nxt: dict[int, float] = {}
        for s, p in conv.items():
            for i, q in d.items():
                nxt[s + i] = nxt.get(s + i, 0.0) + p * q
        conv = nxt
    return sum(p for s, p in conv.items() if s >= obs)


def cmh_odds_ratio(strata: list[tuple[int, int, int, int]]) -> float | None:
    num = den = 0.0
    for a, n1, b, n2 in strata:
        n = n1 + n2
        num += a * (n2 - b) / n
        den += b * (n1 - a) / n
    return num / den if den else None


def main(argv: list[str]) -> int:
    dirs = [Path(a) for a in argv] or [Path("eval-out/gap-r4")]
    per: dict[Path, dict[str, tuple[int, int]]] = {d: counts(d) for d in dirs}
    for d, c in per.items():
        print(f"\n## {d}")
        base = c.get("baseline-harness")
        for arm, (k, n) in sorted(c.items()):
            line = f"  {arm:18} strict_fix {k}/{n}"
            if base and arm != "baseline-harness":
                p = fisher_gt(k, n, base[0], base[1])
                diff = k - base[0]
                nominal = "GAP" if p < ALPHA and diff >= MIN_DIFF else "no gap"
                corrected = "GAP" if p < CORRECTED and diff >= MIN_DIFF else "no gap"
                line += (f"   vs baseline {base[0]}/{base[1]}: diff {diff:+d}, "
                         f"Fisher one-sided p = {p:.4f}   nominal: {nominal}   "
                         f"corrected: {corrected}")
            print(line)
    if len(dirs) > 1:
        strata = [(c["ares-blue-sweep"][0], c["ares-blue-sweep"][1], c["baseline-harness"][0],
                   c["baseline-harness"][1]) for c in per.values()
                  if "ares-blue-sweep" in c and "baseline-harness" in c]
        if strata:
            tot_a = sum(s[0] for s in strata)
            tot_b = sum(s[2] for s in strata)
            odds = cmh_odds_ratio(strata)
            print(f"\n## pooled sweep vs baseline over {len(strata)} cases: sweep {tot_a}/"
                  f"{sum(s[1] for s in strata)}, baseline {tot_b}/{sum(s[3] for s in strata)}; "
                  f"stratified exact one-sided p = {stratified_exact(strata):.4f}; "
                  f"CMH common odds ratio = {'undefined' if odds is None else f'{odds:.2f}'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
