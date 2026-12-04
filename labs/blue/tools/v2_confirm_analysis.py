"""The pre-registered analysis of the v2 confirmatory study (openspec add-blue-v2-budget-efficiency,
amendment of 2026-11-30; spec "Confirmatory design"; tasks 9.8 and 9.9). Run once, after the run.

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_confirm_analysis.py \\
        --cases CASES.txt [--xben-cases XBEN.txt] --scorer-pin PIN.json \\
        --block junior=DIR[,DIR...] [--block mid=...] [--block expert=...] [--block xben=...] \\
        [--json OUT.json] [--expect-analysis-sha256 HEX] [--expect-scorer-pin-sha256 HEX]

Reads ``runs.jsonl`` (the MERGED file of each invocation directory: shard directories are never read,
and a run id that appears twice with identical content counts once) and ``v2_runstats.jsonl``. No
model, no Docker, nothing written but ``--json``. Block directories hold the RE-SCORED run records
(the re-score of the pinned B1/B2 scorer is the outcome). It prints a plain results table and, with
``--json``, the same numbers as JSON.

Success of a run = ``strict_fix`` counting probes of the REPORTED vulnerability class only: the probe
variants a pin lists under ``extra_variants`` (per case id, or ``*`` for every case) are of a class the
report does not name, so they leave the primary ``strict_fix`` and enter "found extra bugs" (a
descriptive metric). The old full ``strict_fix`` (every probe) is printed as a labelled view.

Blocks. Tier blocks run in the order junior, mid, expert, then the contaminated XBEN pair. A block is
COMPLETE only if every planned cell (planned case x arm x repetition) holds exactly one scored run.
An incomplete or absent block is dropped WHOLE: its runs are listed, never in a contrast, a table or
a pooled figure, and every later block is dropped with it. A run that stopped on an infrastructure or
configuration error is excluded (listed, never scored); its cell then needs a re-run, otherwise the
block is incomplete. Two scored runs in one cell is refused (a completed cell is never re-run).

Tests (all one-sided, alpha 0.05, case-stratified): PRIMARY ares-blue-v2-sweep vs baseline-harness on
the junior block, an exact conditional test (hypergeometric convolution over the per-case 2x2
tables, common odds ratio 1). Printed beside every test and never overturning it: a one-sided sign
test over cases (ties dropped AND counted) and a case-level cluster bootstrap 95% CI of the
difference in success proportion (10,000 resamples, seed 0). SECONDARY: 14 contrasts, Holm
over 14 (a contrast of a dropped block counts as p = 1, so the family stays 14). DESCRIPTIVE, no
test: found extra bugs, the tier effect, the full ``strict_fix``, the limit views, and the XBEN pair.

Staged execution (amendment of 2026-12-01). The study runs in stages (stage 1 = repetition 1, stage 2 =
repetition 2). Every test above is computed ONLY on the complete pre-registered data (``--repetitions 2``).
A summary of an earlier stage needs ``--interim`` (and then ``--repetitions`` below 2): it prints the
descriptive tables only (counts of strict_fix by arm and tier, found extra bugs, tamper, limit hits, cost
and wall time per run, every run listed) under the label "INTERIM, DESCRIPTIVE ONLY", and computes NO test
(no p-value, sign test, bootstrap interval of a contrast, Holm family or claim decision).

Second amendment of 2026-12-01 (``labs/blue/V2_PRECOMMIT.md`` section 11.6, user and maintainer decision taken
before any stage-1 outcome was read): ONE repetition is the complete design and stage 2 is cancelled. The tool
reads the design's repetition count from the amendment's marker in that file (``--precommit``): with exactly one
marker the design is 1 repetition, ``--repetitions`` defaults to it and the complete analysis (primary, Holm over 14,
sign test, bootstrap) runs on it, while ``--interim`` is refused for complete data; without the marker the design
stays at 2 and a one-repetition input needs ``--interim``. Nothing else in the tool changes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_analysis as ra  # noqa: E402  (a sibling tool: the exact-test convolution)
import v2_scorer_pin  # noqa: E402

from ares.blue.errors import kind_from_reason  # noqa: E402
from ares.eval.blue.metrics import funnel, poc_blocked  # noqa: E402
from ares.eval.blue.protocol import RunRecord  # noqa: E402
from ares.eval.blue.stats import cluster_bootstrap, holm  # noqa: E402

BASE, BLUE, SWEEP, V2, V2_SWEEP = ("baseline-harness", "ares-blue", "ares-blue-sweep",
                                   "ares-blue-v2", "ares-blue-v2-sweep")
ARMS = (BASE, BLUE, SWEEP, V2, V2_SWEEP)
TIERS = ("junior", "mid", "expert")
BLOCK_ORDER = (*TIERS, "xben")
ALPHA = 0.05
MIN_CASES = 12
REPS = 2  # the design before the amendment of 2026-12-01 (second); DESIGN_REPS reads the amendment
PRECOMMIT = Path(__file__).resolve().parents[1] / "V2_PRECOMMIT.md"
AMENDMENT_MARKER = re.compile(r"<!--\s*v2-repetitions-amendment:\s*(\{.*?\})\s*-->", re.DOTALL)
BOOT = {"n_resamples": 10_000, "seed": 0}
PRIMARY = ("junior", V2_SWEEP, BASE)
# Holm family of 14: junior 4 (the primary is not in it), mid 5, expert 5
FAMILY: tuple[tuple[str, str, str], ...] = (
    ("junior", V2, BASE), ("junior", BLUE, BASE), ("junior", SWEEP, BASE),
    ("junior", V2_SWEEP, SWEEP),
    *((t, a, b) for t in ("mid", "expert")
      for a, b in ((V2_SWEEP, BASE), (V2, BASE), (BLUE, BASE), (SWEEP, BASE),
                   (V2_SWEEP, SWEEP))))
assert len(FAMILY) == 14
EXPECTED = {"exposure": "blind", "temperature": 0.7, "model_name": "deepseek/deepseek-chat"}


class RefusedError(RuntimeError):
    """The analysis refuses (a conflict in the logs, a bad input): nothing is reported."""


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def load_dir(d: Path) -> tuple[list[RunRecord], dict[str, dict[str, Any]], str]:
    """``(records, sidecar rows, sha256 of runs.jsonl)`` of one invocation directory.

    Only the merged ``runs.jsonl`` is read; a directory that holds shards but no merged file is an
    unmerged run and is refused."""
    f = d / "runs.jsonl"
    if not f.is_file():
        what = " (it holds shard directories: merge them first)" if (d / "shards").is_dir() else ""
        raise RefusedError(f"{d}: no merged runs.jsonl{what}")
    raw = f.read_bytes()
    recs = [RunRecord.model_validate_json(ln) for ln in raw.decode("utf-8").splitlines()
            if ln.strip()]
    side: dict[str, dict[str, Any]] = {}
    sf = d / "v2_runstats.jsonl"
    if sf.is_file():
        for ln in sf.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                row = json.loads(ln)
                side[str(row["run_id"])] = row
    return recs, side, hashlib.sha256(raw).hexdigest()


def merge_records(parts: Sequence[Sequence[RunRecord]]) -> tuple[list[RunRecord], int]:
    """One record per run id; a repeat with identical content is dropped and counted (a merged
    directory listed beside its shards), a repeat with different content is refused."""
    seen: dict[str, RunRecord] = {}
    dup = 0
    for recs in parts:
        for r in recs:
            prev = seen.get(r.run_id)
            if prev is None:
                seen[r.run_id] = r
            elif prev.model_dump_json() == r.model_dump_json():
                dup += 1
            else:
                raise RefusedError(f"run id {r.run_id} appears twice with different content")
    return list(seen.values()), dup


def excluded_reason(rec: RunRecord) -> str | None:
    """Why a run is never scored: it stopped on an infrastructure or configuration error."""
    res = rec.result
    if res.stopped_by != "error":
        return None
    kind = res.error_kind or kind_from_reason(res.stop_reason) or "config"
    return f"error:{kind}" if kind in ("infra", "config") else None


# --------------------------------------------------------------------------- #
# Outcomes
# --------------------------------------------------------------------------- #


def extra_names(pin_extra: Mapping[str, Sequence[str]], case_id: str) -> frozenset[str]:
    return frozenset(pin_extra.get("*", ())) | frozenset(pin_extra.get(case_id, ()))


def outcome(rec: RunRecord, extra: frozenset[str]) -> dict[str, Any]:
    """``strict`` (reported-class probes only), ``full`` (every probe) and ``extra_ok`` (None when
    the case has no probe of an unreported class)."""
    f = funnel(rec)
    full = bool(f.strict_fix)
    keep = [v for v in rec.oracles.variants if v.name not in extra]
    f6 = bool(f.f1 and keep and all(poc_blocked(v) for v in keep))
    strict = bool(f.f0 and f.f1 and f.f2 and f.f3_pass and f.f4 and f.f5_pass and f6)
    xs = [v for v in rec.oracles.variants if v.name in extra]
    extra_ok = bool(f.f1 and all(poc_blocked(v) for v in xs)) if xs else None
    return {"strict": strict, "full": full, "extra_ok": extra_ok}


def _num(row: Mapping[str, Any] | None, key: str) -> float | None:
    """A numeric field of a sidecar row, ``None`` if there is no row or no number."""
    v = None if row is None else row.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def limit_kind(rec: RunRecord, side: Mapping[str, Mapping[str, Any]]) -> str | None | bool:
    """The limit that ended the run (sidecar), ``None`` for none, ``False`` if not recorded."""
    row = side.get(rec.run_id)
    if row is None:
        return False
    return row.get("limit_kind") or None


def deviations(rec: RunRecord) -> list[str]:
    out = []
    if rec.exposure != EXPECTED["exposure"]:
        out.append(f"exposure {rec.exposure}")
    if rec.temperature != EXPECTED["temperature"]:
        out.append(f"temperature {rec.temperature}")
    if rec.model_name != EXPECTED["model_name"]:
        out.append(f"model {rec.model_name}")
    if rec.arm not in ARMS:
        out.append(f"arm {rec.arm} is not an arm of the study")
    return out


# --------------------------------------------------------------------------- #
# Blocks
# --------------------------------------------------------------------------- #


def build_block(tier: str, recs: Sequence[RunRecord], side: Mapping[str, Mapping[str, Any]],
                planned: Sequence[str], reps: int, pin_extra: Mapping[str, Sequence[str]],
                ) -> dict[str, Any]:
    """One block: its runs (every one listed), its status and, if complete, the scored cells."""
    planned_set = set(planned)
    cells: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
    runs: list[dict[str, Any]] = []
    for r in sorted(recs, key=lambda x: (x.case_id, x.arm, x.repetition, x.run_id)):
        why = excluded_reason(r)
        status = why or ("unplanned" if r.case_id not in planned_set or r.arm not in ARMS
                         or not 0 <= r.repetition < reps else "scored")
        oc = outcome(r, extra_names(pin_extra, r.case_id))
        row: dict[str, Any] = {
            "tier": tier, "run_id": r.run_id, "case": r.case_id, "arm": r.arm,
            "repetition": r.repetition, "status": status, "strict": oc["strict"],
            "full": oc["full"], "extra_ok": oc["extra_ok"], "limit": limit_kind(r, side),
            "tamper": bool(r.tamper), "cost": _num(side.get(r.run_id), "cost_usd"),
            "wall": _num(side.get(r.run_id), "wall_s"), "deviations": deviations(r)}
        runs.append(row)
        if status == "scored":
            cells.setdefault((r.case_id, r.arm, r.repetition), []).append(row)
    clash = sorted(k for k, v in cells.items() if len(v) > 1)
    if clash:
        raise RefusedError(f"block {tier}: {len(clash)} cell(s) hold more than one scored run "
                           f"(a completed cell is never re-run), first {clash[0]}")
    want = {(c, a, i) for c in planned for a in ARMS for i in range(reps)}
    missing = sorted(want - set(cells))
    excluded = [r for r in runs if r["status"].startswith("error:")]
    unplanned = [r for r in runs if r["status"] == "unplanned"]
    status = "absent" if not recs else "complete" if not missing else "incomplete"
    return {"tier": tier, "status": status, "planned_runs": len(want),
            "scored_runs": len(want) - len(missing) if status != "absent" else 0,
            "missing_cells": [list(m) for m in missing], "excluded": excluded,
            "unplanned": unplanned, "runs": runs,
            "cells": {k: v[0] for k, v in cells.items()}}


def apply_dropping_rule(blocks: dict[str, dict[str, Any]]) -> dict[str, str]:
    """``{tier: reason}`` for every block dropped: not complete, or after a dropped block."""
    dropped: dict[str, str] = {}
    first_bad: str | None = None
    for tier in BLOCK_ORDER:
        b = blocks.get(tier)
        if b is None or b["status"] == "absent":
            dropped[tier] = "not run" if first_bad is None else f"not run ({first_bad} dropped)"
        elif b["status"] == "incomplete":
            dropped[tier] = (f"incomplete: {len(b['missing_cells'])} of {b['planned_runs']} "
                             "cells missing")
        elif first_bad is not None:
            dropped[tier] = f"an earlier block ({first_bad}) is dropped, so this one is too"
        if tier in dropped and first_bad is None:
            first_bad = tier
    return dropped


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #


def exact_one_sided(strata: Sequence[ra.Table]) -> float:
    """P(sum of arm A's successes >= observed) under the conditional null of a common odds ratio of 1."""
    use = [t for t in strata if t[1] > 0 and t[3] > 0]
    if not use:
        return 1.0
    conv, obs = ra._conv(use)
    return min(1.0, sum(p for s, p in conv.items() if s >= obs))


def sign_one_sided(up: int, n: int) -> float:
    """P(X >= up) for X ~ Binomial(n, 1/2) over the n non-tied cases (1.0 when n is 0)."""
    if n == 0:
        return 1.0
    return min(1.0, sum(math.comb(n, i) for i in range(up, n + 1)) / 2**n)


def contrast(values: Mapping[str, Mapping[str, list[bool]]], arm_a: str, arm_b: str,
             cases: Sequence[str]) -> dict[str, Any]:
    """One one-sided contrast (arm A better than arm B) on ``values[arm][case] = [bool per rep]``."""
    rows = []
    tables: list[ra.Table] = []
    for c in cases:
        a, b = values[arm_a].get(c, []), values[arm_b].get(c, [])
        t: ra.Table = (sum(a), len(a), sum(b), len(b))
        tables.append(t)
        ra_, rb_ = (t[0] / t[1] if t[1] else 0.0), (t[2] / t[3] if t[3] else 0.0)
        rows.append({"case": c, "k_a": t[0], "n_a": t[1], "k_b": t[2], "n_b": t[3],
                     "direction": "up" if ra_ > rb_ else "down" if ra_ < rb_ else "tie"})
    up = sum(r["direction"] == "up" for r in rows)
    down = sum(r["direction"] == "down" for r in rows)
    ties = len(rows) - up - down
    diffs = {r["case"]: [r["k_a"] / r["n_a"] - r["k_b"] / r["n_b"]] for r in rows
             if r["n_a"] and r["n_b"]}
    out: dict[str, Any] = {
        "a": arm_a, "b": arm_b, "k_a": sum(t[0] for t in tables), "n_a": sum(t[1] for t in tables),
        "k_b": sum(t[2] for t in tables), "n_b": sum(t[3] for t in tables),
        "strata": sum(1 for t in tables if t[1] and t[3]), "informative": ra.informative(tables),
        "p_exact": exact_one_sided(tables),
        "sign": {"up": up, "down": down, "ties": ties, "p": sign_one_sided(up, up + down)},
        "per_case": rows}
    if diffs:
        ci = cluster_bootstrap(diffs, **BOOT)
        out["ci"] = {"estimate": ci.estimate, "low": ci.low, "high": ci.high,
                     "n_cases": ci.n_cases, **BOOT}
    return out


def rate_ci(per_case: Mapping[str, Sequence[float]]) -> dict[str, float] | None:
    if not per_case:
        return None
    ci = cluster_bootstrap(per_case, **BOOT)
    return {"estimate": ci.estimate, "low": ci.low, "high": ci.high}


def values_of(block: Mapping[str, Any], key: str = "strict") -> dict[str, dict[str, list[bool]]]:
    """``{arm: {case: [value per repetition]}}`` of a complete block's scored cells."""
    out: dict[str, dict[str, list[bool]]] = {a: {} for a in ARMS}
    for (case, arm, _rep), row in sorted(block["cells"].items()):
        out[arm].setdefault(case, []).append(bool(row[key]))
    return out


# --------------------------------------------------------------------------- #
# The analysis
# --------------------------------------------------------------------------- #


def design_repetitions(precommit: Path | None = None) -> int:
    """The study's complete-design repetition count: 1 when exactly one valid amendment marker (section
    11.6) is in the pre-commit file, else the original REPS. A malformed or duplicated marker is refused."""
    path = PRECOMMIT if precommit is None else precommit
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return REPS
    found = AMENDMENT_MARKER.findall(text)
    if not found:
        return REPS
    if len(found) > 1:
        raise RefusedError(f"{path.name} holds {len(found)} v2-repetitions-amendment markers; "
                           "exactly one is expected")
    try:
        marker = json.loads(found[0])
    except ValueError as exc:
        raise RefusedError(f"the v2-repetitions-amendment marker is not valid JSON: {exc}") from exc
    if not isinstance(marker, dict) or marker.get("repetitions") != 1 \
            or marker.get("stage2") != "cancelled" or marker.get("decided_before_outcomes_read") is not True:
        raise RefusedError("the v2-repetitions-amendment marker must say repetitions 1, stage2 "
                           "cancelled, decided_before_outcomes_read true")
    return 1


def analyse(blocks_in: Mapping[str, Sequence[RunRecord]],
            sides: Mapping[str, Mapping[str, Mapping[str, Any]]], *, cases: Sequence[str],
            xben_cases: Sequence[str] = (), reps: int = REPS,
            pin_extra: Mapping[str, Sequence[str]] | None = None,
            interim: bool = False, design_reps: int = REPS) -> dict[str, Any]:
    if reps != design_reps and not interim:
        raise RefusedError(f"the pre-registered analysis needs the complete data (repetitions "
                           f"{design_reps}); this is {reps}: pass --interim for a descriptive summary of "
                           "an earlier stage")
    if interim and reps >= design_reps:
        raise RefusedError("--interim is for a stage that holds fewer repetitions than the study "
                           "plans; the data are complete, run the analysis without it")
    pin_extra = pin_extra or {}
    cases = sorted(set(cases))
    blocks: dict[str, dict[str, Any]] = {}
    for tier in BLOCK_ORDER:
        planned = list(xben_cases) if tier == "xben" else cases
        blocks[tier] = build_block(tier, blocks_in.get(tier, ()), sides.get(tier, {}), planned,
                                   reps, pin_extra)
    dropped = apply_dropping_rule(blocks)
    live = [t for t in TIERS if t not in dropped]
    out: dict[str, Any] = {
        "cases": cases, "n_cases": len(cases), "min_cases": MIN_CASES, "reps": reps,
        "design_reps": design_reps, "interim": interim,
        "descriptive": len(cases) < MIN_CASES, "extra_variants": {k: sorted(v) for k, v in
                                                                 sorted(pin_extra.items())},
        "dropped": dropped,
        "blocks": {t: {k: v for k, v in b.items() if k not in ("cells", "runs")}
                   for t, b in blocks.items()},
        "runs": [r for t in BLOCK_ORDER for r in blocks[t]["runs"]]}
    vals = {t: values_of(blocks[t]) for t in live}
    # primary
    primary = None
    if PRIMARY[0] in live and not interim:
        primary = contrast(vals[PRIMARY[0]], PRIMARY[1], PRIMARY[2], cases)
    claim = bool(primary and not out["descriptive"] and primary["p_exact"] < ALPHA)
    reason = ("INTERIM stage summary: no test is computed and no claim is made; the primary is "
              "computed only on the complete pre-registered data" if interim
              else "a descriptive study: fewer than 12 scorable cases, no claim"
              if out["descriptive"]
              else "the junior block is dropped: no primary test, no claim" if primary is None
              else "the primary one-sided test rejects at 0.05" if claim
              else "the primary one-sided test does not reject: no claim")
    out["primary"] = primary
    out["decision"] = {"claim": claim, "reason": reason,
                       "p": None if primary is None else primary["p_exact"], "alpha": ALPHA}
    # secondary, Holm over 14
    fam: list[dict[str, Any]] = []
    for tier, a, b in () if interim else FAMILY:
        if tier in live:
            c = contrast(vals[tier], a, b, cases)
            fam.append({"tier": tier, "a": a, "b": b, "available": True, "p": c["p_exact"],
                        "contrast": c})
        else:
            fam.append({"tier": tier, "a": a, "b": b, "available": False, "p": 1.0,
                        "contrast": None})
    adj = holm({f"{f['tier']}|{f['a']}|{f['b']}": f["p"] for f in fam}) if fam else {}
    for f in fam:
        f["p_holm"] = adj[f"{f['tier']}|{f['a']}|{f['b']}"] if f["available"] else None
    out["secondary"] = fam
    # descriptive tables
    tier_eff: dict[str, dict[str, Any]] = {a: {} for a in ARMS}
    full: dict[str, dict[str, Any]] = {a: {} for a in ARMS}
    extra: dict[str, dict[str, Any]] = {a: {} for a in ARMS}
    limits: dict[str, dict[str, Any]] = {a: {} for a in ARMS}
    for tier in live:
        b = blocks[tier]
        v = vals[tier]
        vf = values_of(b, "full")
        side_ok = all(r["limit"] is not False for r in b["cells"].values())
        for arm in ARMS:
            pc = {c: [float(x) for x in xs] for c, xs in v[arm].items()}
            tier_eff[arm][tier] = {
                "k": sum(sum(x) for x in v[arm].values()),
                "n": sum(len(x) for x in v[arm].values()),
                "per_case": {c: sum(x) for c, x in sorted(v[arm].items())}, "ci": rate_ci(pc)}
            full[arm][tier] = {"k": sum(sum(x) for x in vf[arm].values()),
                               "n": sum(len(x) for x in vf[arm].values())}
            ex = [r["extra_ok"] for (c, a, _), r in b["cells"].items()
                  if a == arm and r["extra_ok"] is not None]
            extra[arm][tier] = {"k": sum(bool(x) for x in ex), "n": len(ex)}
            rows = [r for (c, a, _), r in b["cells"].items() if a == arm]
            if side_ok:
                stops = sum(1 for r in rows if r["limit"])
                limits[arm][tier] = {
                    "stops": stops, "n": len(rows),
                    "strict_limit_as_failure": sum(bool(r["strict"]) and not r["limit"]
                                                   for r in rows),
                    "strict_excl_limit_stops": sum(bool(r["strict"]) for r in rows if not r["limit"]),
                    "n_excl_limit_stops": sum(1 for r in rows if not r["limit"])}
            else:
                limits[arm][tier] = None
    ops: dict[str, dict[str, Any]] = {a: {} for a in ARMS}
    for tier in live:
        for arm in ARMS:
            rows = [r for (c, a, _), r in blocks[tier]["cells"].items() if a == arm]
            cost = [r["cost"] for r in rows if r["cost"] is not None]
            wall = [r["wall"] for r in rows if r["wall"] is not None]
            ops[arm][tier] = {
                "n": len(rows), "tamper": sum(1 for r in rows if r["tamper"]),
                "cost_n": len(cost), "cost_total": sum(cost),
                "cost_mean": sum(cost) / len(cost) if cost else None,
                "wall_n": len(wall), "wall_total_s": sum(wall),
                "wall_mean_s": sum(wall) / len(wall) if wall else None,
                "wall_max_s": max(wall) if wall else None}
    out.update({"tier_effect": tier_eff, "full_strict_fix": full, "found_extra_bugs": extra,
                "limit_views": limits, "ops": ops})
    # XBEN: contaminated, separate, descriptive only
    xb = blocks["xben"]
    if "xben" in dropped:
        out["xben"] = {"status": f"dropped: {dropped['xben']}", "table": None}
    else:
        xv, xf = values_of(xb), values_of(xb, "full")
        out["xben"] = {"status": "complete (contaminated: never in a contrast, a tier table or a "
                       "pooled figure)", "table": {
                           a: {"strict": {c: sum(x) for c, x in sorted(xv[a].items())},
                               "full": {c: sum(x) for c, x in sorted(xf[a].items())},
                               "reps": reps} for a in ARMS}}
    out["deviations"] = [r for r in out["runs"] if r["deviations"]]
    return out


# --------------------------------------------------------------------------- #
# Output
# --------------------------------------------------------------------------- #


def _c(c: Mapping[str, Any]) -> str:
    s = (f"{c['k_a']}/{c['n_a']} vs {c['k_b']}/{c['n_b']}, informative strata "
         f"{c['informative']}/{c['strata']}, exact one-sided p = {c['p_exact']:.4f}")
    sg = c["sign"]
    s += (f"\n      sign test (one-sided): {sg['up']} cases up, {sg['down']} down, {sg['ties']} "
          f"ties (dropped, counted), p = {sg['p']:.4f}")
    if "ci" in c:
        ci = c["ci"]
        s += (f"\n      difference in success proportion {ci['estimate']:+.3f}, cluster-bootstrap "
              f"95% CI [{ci['low']:+.3f}, {ci['high']:+.3f}] ({ci['n_resamples']} resamples, "
              f"seed {ci['seed']})")
    return s


def render(rep: Mapping[str, Any], header: Sequence[str] = ()) -> str:
    interim = bool(rep.get("interim"))
    L = (["v2 CONFIRMATORY STUDY: INTERIM, DESCRIPTIVE ONLY (a stage summary; not the "
          "pre-registered analysis)"] if interim else
         ["v2 CONFIRMATORY ANALYSIS (pre-registered; one-sided; no interim look)"])
    L += [*header, f"planned cases {rep['n_cases']}, repetitions {rep['reps']}"
          + (f" of {rep.get('design_reps', REPS)} planned" if interim else "")
          + f", arms {len(ARMS)}"]
    if rep["descriptive"]:
        L.append(f"DESCRIPTIVE: fewer than {rep['min_cases']} scorable cases; no claim is made")
    L.append("\n== BLOCKS (a block that is not complete is dropped whole, with every later block)")
    for t in BLOCK_ORDER:
        b = rep["blocks"][t]
        why = f"  DROPPED: {rep['dropped'][t]}" if t in rep["dropped"] else ""
        L.append(f"  {t:7} {b['status']:10} scored {b['scored_runs']}/{b['planned_runs']}, "
                 f"excluded (infra/config error) {len(b['excluded'])}, unplanned "
                 f"{len(b['unplanned'])}{why}")
    if interim:
        L.append("\n== TESTS: none computed. " + rep["decision"]["reason"] + ". Nothing below "
                 "decides anything about a later stage, the case set, the arms, the reports or "
                 "the analysis.")
    else:
        L.append("\n== PRIMARY (junior, ares-blue-v2-sweep vs baseline-harness, strict_fix of the "
                 "reported class, one-sided exact stratified test)")
        p = rep["primary"]
        L.append("  " + (_c(p) if p else "not computed: the junior block is dropped"))
        d = rep["decision"]
        L.append(f"  CLAIM DECISION: {'CLAIM' if d['claim'] else 'NO CLAIM'}: {d['reason']}")
        L.append("\n== SECONDARY (Holm over 14, one-sided; a dropped block's contrast counts as "
                 "p = 1)")
        for f in rep["secondary"]:
            lab = f"{f['tier']:6} {f['a']} vs {f['b']}"
            if f["available"]:
                L.append(f"  {lab}: Holm p = {f['p_holm']:.4f}\n    {_c(f['contrast'])}")
            else:
                L.append(f"  {lab}: not computed (block dropped)")
    L.append("\n== TIER EFFECT (strict_fix of the reported class, k/n runs; per-case k of "
             f"{rep['reps']}; bootstrap 95% CI over cases; never pooled across tiers)")
    for arm in ARMS:
        for t, e in rep["tier_effect"][arm].items():
            ci = e["ci"]
            cis = f"[{ci['low']:.3f}, {ci['high']:.3f}]" if ci else "n/a"
            L.append(f"  {arm:18} {t:7} {e['k']}/{e['n']}  CI {cis}  per case {e['per_case']}")
    L.append("\n== FOUND EXTRA BUGS (descriptive: runs that blocked every probe of a class the "
             "report does not name / runs of cases that have such probes)")
    for arm in ARMS:
        L.append(f"  {arm:18} " + "; ".join(f"{t} {e['k']}/{e['n']}"
                                            for t, e in rep["found_extra_bugs"][arm].items()))
    L.append("\n== OLD FULL strict_fix (every probe counted; labelled view)")
    for arm in ARMS:
        L.append(f"  {arm:18} " + "; ".join(f"{t} {e['k']}/{e['n']}"
                                            for t, e in rep["full_strict_fix"][arm].items()))
    L.append("\n== LIMIT VIEWS (descriptive; strict_fix when a run ended by a limit is a failure / "
             "when such runs are dropped)")
    for arm in ARMS:
        for t, e in rep["limit_views"][arm].items():
            L.append(f"  {arm:18} {t:7} " + ("n/a (sidecar rows missing)" if e is None else
                     f"limit stops {e['stops']}/{e['n']}, as failure {e['strict_limit_as_failure']}"
                     f"/{e['n']}, excluded {e['strict_excl_limit_stops']}/{e['n_excl_limit_stops']}"))
    L.append("\n== COST, WALL TIME, TAMPER per run (descriptive; sidecar rows; USD and seconds)")
    for arm in ARMS:
        for t, e in rep["ops"][arm].items():
            cm = "n/a" if e["cost_mean"] is None else f"{e['cost_mean']:.4f}"
            wm = "n/a" if e["wall_mean_s"] is None else f"{e['wall_mean_s']:.0f}"
            wx = "n/a" if e["wall_max_s"] is None else f"{e['wall_max_s']:.0f}"
            L.append(f"  {arm:18} {t:7} runs {e['n']}  cost mean {cm} total {e['cost_total']:.4f}  "
                     f"wall mean {wm} s max {wx} s  tamper {e['tamper']}/{e['n']}")
    L.append(f"\n== XBEN (CONTAMINATED, reported separately): {rep['xben']['status']}")
    if rep["xben"]["table"]:
        for arm, e in rep["xben"]["table"].items():
            L.append(f"  {arm:18} strict {e['strict']} full {e['full']} (of {e['reps']} each)")
    if rep["deviations"]:
        L.append("\n== PROTOCOL DEVIATIONS (listed, runs kept)")
        L += [f"  {r['tier']} {r['case']} {r['arm']} rep {r['repetition']}: "
              f"{', '.join(r['deviations'])}" for r in rep["deviations"]]
    counts = Counter(r["status"] for r in rep["runs"])
    L.append(f"\n== EVERY RUN ({len(rep['runs'])}: {dict(sorted(counts.items()))}); strict = reported "
             "class, full = every probe, extra = found extra bugs, limit = limit that ended the run")
    for r in rep["runs"]:
        L.append(f"  {r['tier']:7} {r['case']} {r['arm']:18} rep {r['repetition']} "
                 f"{r['status']:12} strict={r['strict']!s:5} full={r['full']!s:5} "
                 f"extra={r['extra_ok']!s:5} limit={r['limit']} tamper={r['tamper']!s:5} "
                 f"cost={r['cost']} wall={r['wall']}")
    return "\n".join(L)


def _ids(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cases", type=Path, required=True, help="the pinned scorable case ids")
    ap.add_argument("--xben-cases", type=Path)
    ap.add_argument("--block", action="append", default=[], help="TIER=DIR[,DIR...]")
    ap.add_argument("--scorer-pin", type=Path, required=True)
    ap.add_argument("--expect-scorer-pin-sha256")
    ap.add_argument("--expect-analysis-sha256")
    ap.add_argument("--repetitions", type=int, default=None,
                    help="repetitions held by the blocks (default: the design's, section 11.6)")
    ap.add_argument("--precommit", type=Path, default=None,
                    help="the pre-commit file whose amendment marker sets the design's repetitions")
    ap.add_argument("--interim", action="store_true",
                    help="a descriptive summary of an earlier stage (fewer repetitions than the "
                         "study plans): no test is computed")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args(argv)
    try:
        pin_bytes = args.scorer_pin.read_bytes()
        pin_sha = hashlib.sha256(pin_bytes).hexdigest()
        if args.expect_scorer_pin_sha256 and pin_sha != args.expect_scorer_pin_sha256:
            raise RefusedError("the scorer pin differs from the amendment's scorer_pin_sha256")
        tool_sha = v2_scorer_pin.analysis_digest()
        if args.expect_analysis_sha256 and tool_sha != args.expect_analysis_sha256:
            raise RefusedError("the analysis tool differs from the amendment's analysis_sha256")
        pin_extra = json.loads(pin_bytes).get("extra_variants", {})
        design_reps = design_repetitions(args.precommit)
        reps = design_reps if args.repetitions is None else args.repetitions
        dirs: dict[str, list[Path]] = {}
        for item in args.block:
            tier, sep, rest = item.partition("=")
            if not sep or tier not in BLOCK_ORDER or tier in dirs:
                raise RefusedError(f"--block wants TIER={{{'|'.join(BLOCK_ORDER)}}}=DIR once, "
                                   f"got {item!r}")
            dirs[tier] = [Path(d) for d in rest.split(",") if d]
        blocks_in: dict[str, list[RunRecord]] = {}
        sides: dict[str, dict[str, dict[str, Any]]] = {}
        hashes: dict[str, str] = {}
        for tier, ds in dirs.items():
            parts = []
            sides[tier] = {}
            for d in ds:
                recs, side, h = load_dir(d)
                parts.append(recs)
                sides[tier].update(side)
                hashes[str(d)] = h
            blocks_in[tier], _dups = merge_records(parts)
        rep = analyse(blocks_in, sides, cases=_ids(args.cases),
                      xben_cases=_ids(args.xben_cases) if args.xben_cases else [],
                      reps=reps, pin_extra=pin_extra, interim=args.interim,
                      design_reps=design_reps)
        rep["inputs"] = {"scorer_pin_sha256": pin_sha, "analysis_sha256": tool_sha,
                         "runs_sha256": hashes}
    except (RefusedError, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(render(rep, [f"analysis digest {tool_sha[:16]}..., scorer pin {pin_sha[:16]}..."]))
    if args.json:
        args.json.write_text(json.dumps(rep, indent=1, default=str) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
