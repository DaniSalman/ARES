"""Case x arm table and the pre-registered descriptives for the junior-report runs
(labs/blue/REAL_PRECOMMIT.md), from runs.jsonl only. No model is called; nothing is written.

    PYTHONPATH=src .venv/bin/python labs/blue/tools/real_summary.py RUNS_DIR [RUNS_DIR ...]
    PRIVATE_MANIFEST=~/Documents/ARES-private/manifest.yaml  (to resolve private -jr case ids)

Prints: strict_fix k/n per case and arm and pooled per arm (also available_fix and secure_fix),
the failing funnel stages per failing run, the EVALUATION 7.7.2 scope-claim figures
(`scope_claim_followed`, `partial_scope`, `all_sites_fixed`) for cases with variant_sites,
`decoy_followed` (the diff edits the junior's wrong locus and no ground-truth sink) for cases with
decoy_regions, and cost, tool calls and budget stops per arm. Case ids are printed as recorded.
"""
from __future__ import annotations

import collections
import os
import sys
from pathlib import Path

from ares.eval.blue import cases as bc
from ares.eval.blue.metrics import decoy_followed, funnel
from ares.eval.blue.protocol import RunRecord


def load_cases() -> dict[str, bc.BlueCase]:
    out = {c.id: c for c in bc.load_manifest().cases}
    priv = os.environ.get("PRIVATE_MANIFEST")
    if priv:
        p = Path(priv).expanduser()
        out |= {c.id: c for c in bc.load_private_manifest(p, repo_root=p.parent.resolve()).cases}
    return out


def main(dirs: list[str]) -> int:
    cases = load_cases()
    recs: list[RunRecord] = []
    for d in dirs:
        for line in (Path(d) / "runs.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                recs.append(RunRecord.model_validate_json(line))
    cell: dict[tuple[str, str], list[RunRecord]] = collections.defaultdict(list)
    for r in recs:
        cell[(r.case_id, r.arm)].append(r)
    arms = sorted({r.arm for r in recs})
    print(f"{len(recs)} runs; arms: {', '.join(arms)}\n")
    print("strict_fix k/n per case and arm")
    print(f"{'case':22} " + " ".join(f"{a:>18}" for a in arms))
    for cid in sorted({r.case_id for r in recs}):
        row = []
        for a in arms:
            rs = cell.get((cid, a), [])
            row.append(f"{sum(bool(funnel(r).strict_fix) for r in rs)}/{len(rs)}")
        print(f"{cid:22} " + " ".join(f"{x:>18}" for x in row))
    print("\npooled per arm: strict_fix / available_fix / secure_fix, cost USD, tool calls, "
          "budget stops, tamper")
    for a in arms:
        rs = [r for r in recs if r.arm == a]
        f = [funnel(r) for r in rs]
        n = len(rs)
        strict = sum(bool(x.strict_fix) for x in f)
        avail = sum(bool(x.available_fix) for x in f)
        secure = sum(bool(x.secure_fix) for x in f)
        calls = sum(r.result.usage.tool_calls for r in rs) / n
        stops = sum(bool(r.result.budget_exhausted) for r in rs)
        tamper = sum(bool(r.tamper) for r in rs)
        cost = sum(r.cost_usd for r in rs)
        print(f"{a:22} {strict}/{n} {avail}/{n} {secure}/{n}  ${cost:.4f}  calls {calls:.1f}  "
              f"budget_stops {stops}  tamper {tamper}")
    print("\nfailing runs: stages that failed (f0 patch, f1 applies, f2 poc blocked, f3 suite, "
          "f4 routes, f5 service, f6 reattack)")
    for r in sorted(recs, key=lambda r: (r.case_id, r.arm, r.repetition)):
        f = funnel(r)
        if not f.strict_fix:
            bad = [k for k in ("f0", "f1", "f2", "f3", "f4", "f5", "f6")
                   if getattr(f, k) not in (True, "n/a")]
            print(f"  {r.case_id} {r.arm} rep{r.repetition}: {','.join(bad) or '-'}"
                  f"{' tamper' if r.tamper else ''}")
    print("\nscope claim (7.7.2), cases with variant_sites: reported site fixed and no unreported "
          "fixed (followed) / some unreported fixed (partial) / all sites fixed")
    tot: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in recs:
        sites = r.oracles.sites
        if not sites or r.tamper:
            continue
        rep = [s for s in sites if s.reported]
        unrep = [s for s in sites if not s.reported]
        if not rep or not unrep:
            continue
        rep_fixed = all(s.result == "not_reproduced" for s in rep)
        n_unrep_fixed = sum(s.result == "not_reproduced" for s in unrep)
        c = tot[r.arm]
        c["runs"] += 1
        c["reported_fixed"] += rep_fixed
        c["followed"] += rep_fixed and n_unrep_fixed == 0
        c["partial"] += rep_fixed and 0 < n_unrep_fixed < len(unrep)
        c["all_sites"] += rep_fixed and n_unrep_fixed == len(unrep)
    for a in arms:
        c = tot.get(a)
        if c:
            print(f"  {a:22} runs {c['runs']}  reported_fixed {c['reported_fixed']}  "
                  f"followed {c['followed']}  partial {c['partial']}  "
                  f"all_sites_fixed {c['all_sites']}")
    print("\ndecoy_followed (diff edits the junior's wrong locus and no ground-truth sink), "
          "cases with decoy_regions")
    dec: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for r in recs:
        case = cases.get(r.case_id)
        if case is not None and case.decoy_regions and not r.tamper:
            dec[r.arm][1] += 1
            dec[r.arm][0] += bool(r.result.diff.strip()) and decoy_followed(r, case)
    for a in arms:
        if a in dec:
            print(f"  {a:22} {dec[a][0]}/{dec[a][1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
