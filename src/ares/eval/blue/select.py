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
per strict fix. With 4 dev cases the band is 0.25 wide, so it acts as a
simplicity prior (pre-registered, N4): a more complex arm must beat the simpler
one by more than a whole case.

Screen runs (N6) are the exploit-blind (``exposure == "blind"``) reference-condition
runs, all at the pre-registered shared temperature. Records of arms outside the
screen's planned arm set (e.g. ``baseline-harness``) are excluded, not fatal, and
:attr:`Selection.excluded` says what was left out. :func:`justify` records the
exact call, the sha256 of every input ``runs.jsonl`` and the commit, with
``planned_cases`` taken from the manifest's dev split minus the self-validation
exclusions (each input directory's ``excluded.json``).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import BASE_TOOLS, SHARED_TEMPERATURE, RunRecord, read_jsonl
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
    excluded: tuple[str, ...] = ()  # what was left out of the screen, and why


def screen_records(records: Iterable[RunRecord]) -> list[RunRecord]:
    """The reference-condition ``dev`` runs: clean comments, base tools, no C-big, and
    (N6) exploit-blind only."""
    return [r for r in records if r.split == "dev" and r.corpus != "C-big"
            and r.comments == "clean" and r.tools == BASE_TOOLS and r.exposure == "blind"]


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
    if any(r.temperature != SHARED_TEMPERATURE for r in recs):  # N6
        raise IncompleteScreenError(
            f"the screen ran at temperature {recs[0].temperature}, not the pre-registered "
            f"shared {SHARED_TEMPERATURE}")
    _one({r.budget_hash for r in recs}, "budgets")
    from ares.eval.blue.run import confirmatory_budget_hash

    if recs[0].budget_hash != confirmatory_budget_hash():  # Validator M4-3c
        raise IncompleteScreenError(
            "the screen did not run at the pre-registered dev-screen budget "
            "(configs/blue/dev-screen/budget.yaml)")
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
                    planned_arms: Iterable[str], min_reps: int = MIN_REPS,
                    n_resamples: int = 10_000, seed: int = 0) -> Selection:
    """The champion of a complete, balanced dev screen (see the module docstring).

    Records of arms not in ``planned_arms`` are excluded (reported in
    :attr:`Selection.excluded`); the screen is checked on the rest, and a planned arm
    with no runs is refused. The planned arms are always explicit (QA6 nit): inferring
    them from the records would let a missing arm, or a stray one, silently redefine
    the screen."""
    recs = list(records)
    arms = set(planned_arms)
    if not arms:
        raise IncompleteScreenError("planned_arms is empty: name the screened arms")
    left_out = Counter(r.arm for r in recs if r.arm not in arms)
    excluded = tuple(f"{arm}: {n} run(s) not in the screen's planned arm set"
                     for arm, n in sorted(left_out.items()))
    absent = sorted(arms - {r.arm for r in recs})
    if absent:  # Validator M4-3a: a planned arm with no runs is not a screened arm
        raise IncompleteScreenError(
            f"planned arm(s) {absent} have no runs; pass the arms actually screened "
            "as planned_arms (--arms) and report the omission")
    groups = check_screen([r for r in recs if r.arm in arms], planned_cases,
                          min_reps=min_reps)
    scores = sorted((_score(k, v, n_resamples, seed) for k, v in groups.items()),
                    key=lambda s: (-s.strict_fix, s.key))
    best = scores[0]
    eps = 1e-9
    band = [s for s in scores
            if best.strict_fix - s.strict_fix <= 1 / best.n_cases + eps
            or (s.ci[1] >= best.ci[0] - eps and s.ci[0] <= best.ci[1] + eps)]
    band.sort(key=lambda s: (_simplicity(s.key[0]), s.cost_per_strict_fix, s.key))
    return Selection(champion=band[0], band=tuple(s.key for s in band), scores=tuple(scores),
                     excluded=excluded)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def planned_dev_cases(manifest: Path, runs: Sequence[Path]) -> list[str]:
    """The manifest's dev cases minus every self-validation exclusion recorded next
    to the inputs (``excluded.json``)."""
    from ares.eval.blue.cases import load_manifest

    excluded: set[str] = set()
    for path in runs:
        side = path.parent / "excluded.json"
        if side.is_file():
            excluded |= set(json.loads(side.read_text(encoding="utf-8")))
    return sorted(c.id for c in load_manifest(manifest).cases
                  if c.split == "dev" and c.id not in excluded)


def justify(runs: Sequence[Path], manifest: Path, *,
            planned_arms: Sequence[str],
            planned_cases: Sequence[str] | None = None,
            min_reps: int = MIN_REPS, n_resamples: int = 10_000,
            seed: int = 0) -> dict[str, Any]:
    """The champion justification: the exact :func:`select_champion` call, the sha256
    of every input ``runs.jsonl``, the one commit the screen ran from, and the result.

    ``planned_cases`` (``--planned-cases``) re-checks against the screened case list
    recorded in the justification instead of the live manifest's dev split, so cases
    added to the manifest later cannot change the re-check."""
    paths = [Path(p) for p in runs]
    records = [r for p in paths for r in read_jsonl(p)]
    planned = (sorted(set(planned_cases)) if planned_cases is not None
               else planned_dev_cases(manifest, paths))
    sel = select_champion(records, planned, planned_arms=planned_arms, min_reps=min_reps,
                          n_resamples=n_resamples, seed=seed)
    commits = sorted({r.commit for r in screen_records(records) if r.arm in planned_arms})

    def score(s: ConfigScore) -> dict[str, Any]:
        return {"arm": s.key[0], "config": s.key[1], "budget": s.key[2],
                "strict_fix": s.strict_fix, "ci": list(s.ci), "n_runs": s.n_runs,
                "n_cases": s.n_cases, "cost_per_strict_fix":
                None if math.isinf(s.cost_per_strict_fix) else s.cost_per_strict_fix}

    return {
        "call": (f"select_champion(records, planned_cases={planned!r}, "
                 f"planned_arms={list(planned_arms)!r}, min_reps={min_reps}, "
                 f"n_resamples={n_resamples}, seed={seed})"),
        "inputs": [{"path": str(p), "sha256": _sha256(p),
                    "n_records": sum(1 for _ in read_jsonl(p))} for p in paths],
        "manifest": {"path": str(manifest), "sha256": _sha256(manifest)},
        "commit": commits[0] if len(commits) == 1 else commits,
        "planned_cases": planned,
        "champion": score(sel.champion),
        "band": [list(k) for k in sel.band],
        "scores": [score(s) for s in sel.scores],
        "excluded": list(sel.excluded),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m ares.eval.blue.select RUNS.jsonl... [--manifest M]``: print the
    champion justification as JSON (refuses an incomplete screen, exit 2)."""
    import argparse
    import sys

    from ares.eval.blue.cases import REPO_ROOT

    ap = argparse.ArgumentParser(prog="python -m ares.eval.blue.select")
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--manifest", type=Path, default=REPO_ROOT / "labs/blue/manifest.yaml")
    ap.add_argument("--arms", required=True,
                    help="The planned (screened) arms, comma-separated; each must have runs.")
    ap.add_argument("--planned-cases", default=None,
                    help="The screened dev cases, comma-separated (e.g. the planned_cases "
                         "recorded in champion-justification.json); default: the "
                         "manifest's dev split minus self-validation exclusions.")
    args = ap.parse_args(argv)
    planned = ([c.strip() for c in args.planned_cases.split(",") if c.strip()]
               if args.planned_cases is not None else None)
    try:
        out = justify(args.runs, args.manifest,
                      planned_arms=[a for a in args.arms.split(",") if a],
                      planned_cases=planned)
    except IncompleteScreenError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
