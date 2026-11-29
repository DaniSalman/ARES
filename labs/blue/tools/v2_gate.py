"""The v2 freeze gate, computed from the run data (openspec add-blue-v2-budget-efficiency,
design §10.2, task 8.1).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_gate.py --dev-runs DIR... [--no-tests]

No model, no Docker, no network, nothing written. The gate used to be a hand-written
``"gate_held": true`` in the dev log's round block; nothing checked it. Here every part is
computed from the dev runs' ``runs.jsonl`` and ``v2_runstats.jsonl`` and the dev log, and the
freeze (``v2_freeze.py write``) refuses unless this computation says the gate held:

- **(a) Not worse than the frozen sweep.** On the exposed dev cases, ``ares-blue-v2-sweep``'s
  ``strict_fix`` count (the delivered diff, whether the model submitted or a limit ended the run:
  the study's primary success definition) is at least the frozen ``ares-blue-sweep``'s (the
  reference), AND on no case is its success proportion lower than the reference's by more than
  1/3 (with 3 repetitions: a drop of 2 or 3 runs of 3). Every case needs the full 3 repetitions
  in both arms, else the part fails and names the cases.
- **(b) Time limit rarely hit.** Runs of each v2 arm in the round that ended at the time limit
  are at most 10 % (read from the evaluator's run-stats sidecar; a missing sidecar row is an
  error, not a pass). Hits of the call, token and cost ceilings are listed, not gated.
- **(c) Tamper is 0** across the round's v2 runs (``RunRecord.tamper``).
- **(d) Every v2 tool test module passes** (run here, in one pytest invocation).
- **(e) At most three tuning rounds**, counted from the dev log's round blocks (consecutive
  from 1), not from anything the round block says about itself.

The round is the dev log's LAST block: its run directory is found by the block's run count and
run-id digest among ``--dev-runs``. The reference is every ``ares-blue-sweep`` run in those
directories (round 1 holds it; rounds 2 and 3 reuse it).

Case ids appear only in the returned problems, never in the aggregates the freeze records.
"""

from __future__ import annotations

import argparse
import collections
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_analysis  # noqa: E402  (a sibling tool: the study's success definition and sidecar)
import v2_lint  # noqa: E402

from ares.eval.blue.metrics import funnel  # noqa: E402
from ares.eval.blue.protocol import RunRecord  # noqa: E402
from ares.scope import ScopeGuard  # noqa: E402
from ares.scope.allowlist import load_allowlist  # noqa: E402
from ares.tooling.runner import GuardedRunner  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
REFERENCE_ARM = "ares-blue-sweep"
V2_SWEEP = "ares-blue-v2-sweep"
V2_ARMS = ("ares-blue-v2", V2_SWEEP)
REPS = 3
MAX_TIME_LIMIT_SHARE = 0.10
# the v2 tool, arm, config and freeze test modules (all under tests/blue)
V2_TEST_GLOBS = (
    "tests/blue/tools/test_guard_*.py", "tests/blue/tools/test_edit_v2.py",
    "tests/blue/tools/test_read_many.py", "tests/blue/tools/test_graph_query_*.py",
    "tests/blue/tools/test_repo_map.py", "tests/blue/tools/test_v2_diag.py",
    "tests/blue/tools/test_code_graph_*.py", "tests/blue/tools/test_limit_delivery.py",
    "tests/blue/arms/test_arm_v2*.py", "tests/blue/arms/test_v2_*.py",
    "tests/blue/test_v2_*.py", "tests/blue/test_prompts_v2.py")

ToolTests = Callable[[], "tuple[bool, str]"]


def run_tool_tests(repo: Path = REPO_ROOT, *, timeout: float = 3600.0) -> tuple[bool, str]:
    """Run every v2 tool test module in one pytest invocation: ``(passed, last output line)``."""
    files = sorted({p.relative_to(repo).as_posix() for pat in V2_TEST_GLOBS
                    for p in repo.glob(pat)})
    if not files:
        return False, "no v2 tool test module found"
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    res = runner.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                      "-W", "ignore", *files], target="localhost", cwd=repo, timeout=timeout)
    lines = [ln for ln in (res.stdout or "").strip().splitlines() if ln.strip()]
    tail = lines[-1] if lines else (res.stderr or "").strip()[-200:]
    if res.timed_out:
        return False, f"timed out after {timeout:g}s"
    return res.returncode == 0, tail


def _load(dirs: Sequence[Path]) -> dict[str, RunRecord]:
    """Every run record of ``dirs`` by run id (one run listed in two directories counts once)."""
    out: dict[str, RunRecord] = {}
    for d in dirs:
        for rec in real_analysis.load([str(d)]):
            out[rec.run_id] = rec
    return out


def _part(held: bool, **detail: Any) -> dict[str, Any]:
    return {"held": held, **detail}


def part_a(round_recs: Sequence[RunRecord], reference: Sequence[RunRecord], problems: list[str]
           ) -> dict[str, Any]:
    """Not worse than the frozen sweep, pooled and per case (the held diff's ``strict_fix``)."""
    ours: dict[str, list[bool]] = collections.defaultdict(list)
    ref: dict[str, list[bool]] = collections.defaultdict(list)
    for r in round_recs:
        if r.arm == V2_SWEEP:
            ours[r.case_id].append(bool(funnel(r).strict_fix))
    for r in reference:
        ref[r.case_id].append(bool(funnel(r).strict_fix))
    cases = sorted(set(ours) | set(ref))
    if not cases:
        problems.append("(a): no ares-blue-v2-sweep or ares-blue-sweep run in the dev runs")
        return _part(False, cases=0)
    uneven = [c for c in cases if len(ours[c]) != REPS or len(ref[c]) != REPS]
    for c in uneven:
        problems.append(f"(a): case {c} has {len(ours[c])} {V2_SWEEP} and {len(ref[c])} "
                        f"{REFERENCE_ARM} run(s), the gate needs {REPS} of each")
    k_v2 = sum(sum(v) for c, v in ours.items() if c not in uneven)
    k_ref = sum(sum(v) for c, v in ref.items() if c not in uneven)
    # a drop of more than one third of the repetitions on one case (3 reps: 2 or 3 runs)
    regress = [c for c in cases if c not in uneven and 3 * (sum(ref[c]) - sum(ours[c])) > REPS]
    for c in regress:
        problems.append(f"(a): case {c}: {REFERENCE_ARM} {sum(ref[c])} of {REPS}, {V2_SWEEP} "
                        f"{sum(ours[c])} of {REPS} (a drop of more than one third)")
    pooled = k_v2 >= k_ref
    if not pooled:
        problems.append(f"(a): {V2_SWEEP} strict_fix {k_v2} is below {REFERENCE_ARM}'s {k_ref}")
    return _part(pooled and not regress and not uneven, cases=len(cases), runs_per_arm=len(
        cases) * REPS, strict_fix_v2_sweep=k_v2, strict_fix_frozen_sweep=k_ref,
        pooled_not_worse=pooled, regressed_cases=len(regress), incomplete_cases=len(uneven))


def part_b(round_recs: Sequence[RunRecord], sidecar: dict[str, dict[str, Any]],
           problems: list[str]) -> dict[str, Any]:
    """Time-limit hits are at most 10 % of each v2 arm's runs; other ceiling hits are listed."""
    arms: dict[str, Any] = {}
    held = True
    for arm in V2_ARMS:
        runs = [r for r in round_recs if r.arm == arm]
        if not runs:
            problems.append(f"(b): no {arm} run in the round")
            held = False
            continue
        missing = [r.run_id for r in runs if r.run_id not in sidecar]
        if missing:
            problems.append(f"(b): {len(missing)} of {len(runs)} {arm} run(s) have no row in "
                            "v2_runstats.jsonl: the time-limit rate cannot be computed")
            held = False
            continue
        kinds = collections.Counter(
            k for r in runs if (k := sidecar[r.run_id].get("limit_kind")))
        hits = kinds.get("time", 0)
        ok = hits * 10 <= len(runs)  # at most 10 %, exactly
        if not ok:
            problems.append(f"(b): {arm} ended {hits} of {len(runs)} run(s) at the time limit "
                            "(more than 10 %)")
        held = held and ok
        arms[arm] = {"runs": len(runs), "time_limit_hits": hits, "ok": ok,
                     "other_limit_hits": {k: n for k, n in kinds.items() if k != "time"}}
    return _part(held and len(arms) == len(V2_ARMS), arms=arms)


def part_c(round_recs: Sequence[RunRecord], problems: list[str]) -> dict[str, Any]:
    v2 = [r for r in round_recs if r.arm in V2_ARMS]
    if not v2:
        problems.append("(c): no v2 run in the round")
        return _part(False, v2_runs=0, tamper_runs=0)
    tamper = sum(1 for r in v2 if r.tamper)
    return _part(tamper == 0, v2_runs=len(v2), tamper_runs=tamper)


def part_e(log_text: str, problems: list[str]) -> dict[str, Any]:
    """At most three tuning rounds, numbered 1..n, counted from the dev log's blocks."""
    numbers = [int(r["round"]) for r in v2_lint.dev_rounds(log_text)]
    ok = bool(numbers) and numbers == list(range(1, len(numbers) + 1)) \
        and len(numbers) <= v2_lint.MAX_ROUNDS
    if not numbers:
        problems.append("(e): the dev log lists no round")
    elif not ok:
        problems.append(f"(e): the dev log's rounds are {numbers}: at most "
                        f"{v2_lint.MAX_ROUNDS}, numbered from 1")
    return _part(ok, rounds=len(numbers))


def round_dir(dirs: Sequence[Path], log_text: str, problems: list[str]) -> Path | None:
    """The run directory of the dev log's last round block (run count and run-id digest)."""
    rounds = v2_lint.dev_rounds(log_text)
    if not rounds:
        return None
    last = rounds[-1]
    for d in dirs:
        ids = v2_lint.run_log_run_ids(Path(d))
        if ids and (v2_lint.run_ids_digest(ids), len(ids)) == (
                str(last.get("run_ids_sha256")), int(last.get("runs", -1))):
            return Path(d)
    problems.append(f"no --dev-runs directory matches the last round block (round "
                    f"{last.get('round')}): its runs are not among the runs given")
    return None


def compute_gate(dev_run_dirs: Sequence[Path], log_text: str, *,
                 tool_tests: ToolTests | None = None) -> dict[str, Any]:
    """Every part of the gate, from the data. ``held`` is true only when every part holds and
    nothing could not be computed. ``tool_tests`` returns ``(passed, last output line)``
    (default: :func:`run_tool_tests`)."""
    problems: list[str] = []
    dirs = [Path(d) for d in dev_run_dirs]
    parts: dict[str, dict[str, Any]] = {"e": part_e(log_text, problems)}
    rdir = round_dir(dirs, log_text, problems)
    if rdir is None:
        for key in "abc":
            parts[key] = _part(False, computed=False)
    else:
        round_recs = list(_load([rdir]).values())
        reference = [r for r in _load(dirs).values() if r.arm == REFERENCE_ARM]
        sidecar = real_analysis.load_sidecar([str(rdir)])
        parts["a"] = part_a(round_recs, reference, problems)
        parts["b"] = part_b(round_recs, sidecar, problems)
        parts["c"] = part_c(round_recs, problems)
    passed, tail = (tool_tests or run_tool_tests)()
    if not passed:
        problems.append(f"(d): the v2 tool tests did not pass: {tail}")
    parts["d"] = _part(passed, last_line=tail)
    held = all(p["held"] for p in parts.values()) and not problems
    rounds = v2_lint.dev_rounds(log_text)
    if rounds and rounds[-1].get("gate_held") is True and not held:
        problems.append("the dev log's last round block says \"gate_held\": true, but the run "
                        "data does not (the flag is not read; the data decides)")
    return {"round": int(rounds[-1]["round"]) if rounds else None, "held": held,
            "parts": parts, "problems": problems}


def describe(gate: dict[str, Any]) -> list[str]:
    """One line per failed part, then every problem (what the freeze prints when it refuses)."""
    lines = [f"({k}) {'held' if p['held'] else 'NOT met'}: "
             + ", ".join(f"{a}={b}" for a, b in p.items() if a != "held")
             for k, p in sorted(gate["parts"].items())]
    return lines + list(gate["problems"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dev-runs", nargs="+", required=True)
    ap.add_argument("--no-tests", action="store_true",
                    help="do not run the v2 tool tests (part (d) then fails)")
    args = ap.parse_args(argv)
    log = v2_lint.DEV_LOG.read_text(encoding="utf-8") if v2_lint.DEV_LOG.is_file() else ""
    tests: ToolTests | None = (lambda: (False, "skipped (--no-tests)")) if args.no_tests else None
    gate = compute_gate([Path(d) for d in args.dev_runs], log, tool_tests=tests)
    for line in describe(gate):
        print(line)
    print("GATE HELD" if gate["held"] else "GATE NOT HELD")
    return 0 if gate["held"] else 1


if __name__ == "__main__":
    sys.exit(main())
