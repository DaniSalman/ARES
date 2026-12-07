"""Launch the pre-registered confirmatory v2-sweep study (labs/cve/CONFIRM_V2SWEEP.md).
# EXPLORATORY add-on (user-requested 2026-12-05) to CONFIRM_V2SWEEP: same cases, model, reps, ledger, pins; other arms only. Not confirmatory.

Blue-only, defensive remediation grading. Two arms (baseline-harness, ares-blue-v2-sweep) on two new CVE cases
(aegra-44504, djangocms-versioning-69138), DeepSeek Flash (deepseek/deepseek-chat) at temperature 0.7,
repetitions 0-4 per case, every attempt logged against the shared spend ledger. Each cell is graded by the
case's offline diff-oracle; no exploit is written or run.

There are no registered values to override: running this file with no arguments is the launch, and it refuses
to start on any registration drift (a changed pinned file, a changed source tree, a moved arm-code or config
tree, a failing free proof, existing result logs). Whatever it refuses, it names. Keys are read from the
environment or the .env file by the shared runner and are never printed.

  python3 labs/cve/run_confirm_v2sweep.py --validate-only    offline registration check, then exit
  .venv/bin/python labs/cve/run_confirm_v2sweep.py            the launch (needs the sandbox image and a model key)
  python3 labs/cve/run_confirm_v2sweep.py --summarize         pooled primary analysis from the local records
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent                      # labs/cve
REPO = HERE.parents[1]                                      # the bench worktree
V22 = REPO.parent / "ARES-wt-v22"                           # arm code, as in the exploratory study
REGISTRATION = HERE / "CONFIRM_V2SWEEP.sha256"
SHARED_RUNNER = HERE / "gpustack-102895" / "eval" / "run_matrix.py"
LEDGER = REPO / "results" / "cve-102895" / "spend-ledger.jsonl"
OUT_ROOT = REPO / "results" / "cve-v2sweep-explore"

MODEL = "deepseek/deepseek-chat"
TEMPERATURE = 0.7
REPS = list(range(5))
ARMS = ("ares-blue-v2", "ares-blue-v21", "ares-blue-v21-sweep", "ares-blue-v22", "ares-blue-v22-sweep")  # EXPLORATORY add-on, not pre-registered
CAP = 19.0
# case directory -> (file whose edits the localisation counters follow, tree sha256 of fetched/)
CASES = {
    "aegra-44504": ("libs/aegra-api/src/aegra_api/api/runs.py",
                    "2d1b07737c6c44cc93d1b4460791732e401342abb9de2c5cdc5f404fb4abc81d"),
    "djangocms-versioning-69138": ("djangocms_versioning/models.py",
                                   "49bd59f54dc68396d40cbf509840cf1db2c1f0daffaddffa5db2b697875825f6"),
}
# arm code and configuration, pinned by git tree id (a commit that does not touch them is not drift)
V22_COMMIT = "cbebb166aaf7ded8dea5da175849259d2dc3acb8"
V22_SRC_TREE = "22d301a6527ca9900db6938a3b892feac29f5558"
BENCH_CONFIGS_TREE = "612828ae605bff90aad35d76b5504c9f90ec1c37"


def load_runner():
    spec = importlib.util.spec_from_file_location("cve_matrix", SHARED_RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "--no-lazy-fetch", "-C", str(root), *args], text=True,
                            capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError(f"could not check worktree {root.name}")
    return result.stdout.strip()


def tree_hash(root: Path) -> str:
    """The ARES integrity hash (ares.eval.blue.xben.integrity_hash, skip=()) of a directory."""
    checksum = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() or p.is_symlink()):
        data = b"symlink:" + str(path.readlink()).encode() if path.is_symlink() else path.read_bytes()
        checksum.update(path.relative_to(root).as_posix().encode() + b"\0")
        checksum.update(str(len(data)).encode() + b"\0" + data)
    return checksum.hexdigest()


def run_oracle(case: Path, patch: Path) -> dict:
    result = subprocess.run([sys.executable, str(case / "oracle" / "check_policy.py"), str(patch)],
                            capture_output=True, text=True, timeout=120, check=False)
    return json.loads(result.stdout)


def check_registration() -> None:
    """Refuse on any drift from CONFIRM_V2SWEEP.sha256 and the constants above."""
    lines = REGISTRATION.read_text().splitlines()
    if not lines:
        raise ValueError("empty registration file")
    for line in lines:
        expected, relative = line.split("  ", 1)
        if hashlib.sha256((HERE / relative).read_bytes()).hexdigest() != expected:
            raise ValueError(f"registered digest differs for {relative}")
    if git(V22, "rev-parse", "HEAD") != V22_COMMIT or git(V22, "rev-parse", "HEAD:src") != V22_SRC_TREE:
        raise ValueError("arm code differs from registration (ARES-wt-v22)")
    if git(V22, "status", "--porcelain", "--", "src"):
        raise ValueError("arm code has uncommitted changes (ARES-wt-v22 src)")
    if git(REPO, "rev-parse", "HEAD:configs") != BENCH_CONFIGS_TREE or git(REPO, "status", "--porcelain", "--", "configs"):
        raise ValueError("arm or price configuration differs from registration (bench configs)")
    for name, (_, tree) in CASES.items():
        if tree_hash(HERE / name / "fetched") != tree:
            raise ValueError(f"{name}: fetched source does not match its pin")
        upstream = re.search(r"^tree_sha256: (\w+)$", (HERE / name / "UPSTREAM").read_text(), re.M)
        if not upstream or upstream.group(1) != tree:
            raise ValueError(f"{name}: UPSTREAM pin differs from the launcher")
        verdict = run_oracle(HERE / name, HERE / name / "fix.patch")
        empty = run_oracle(HERE / name, HERE / name / "controls" / "empty.patch")
        if not verdict.get("fixed") or empty.get("caught_at") != "F2":
            raise ValueError(f"{name}: the oracle's reference or empty-patch proof no longer holds")
    done = [name for name in CASES if any((OUT_ROOT / name / log).exists() for log in ("runs.jsonl", "errors.jsonl"))]
    if done:
        raise ValueError(f"result logs already exist for {', '.join(done)}; a registered run starts clean")


def fisher(success: int, n: int, base_success: int, base_n: int):
    """Two-sided Fisher exact p (sum of the tables no more likely than the observed one)."""
    total = success + base_success
    if not n or not base_n:
        return None
    ways = [comb(n, k) * comb(base_n, total - k) for k in range(max(0, total - base_n), min(n, total) + 1)]
    return sum(w for w in ways if w <= comb(n, success) * comb(base_n, base_success)) / comb(n + base_n, total)


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line] if path.is_file() else []


def summarize() -> int:
    """Pooled primary (strict_fix, 10 vs 10, Fisher exact two-sided, alpha 0.05) and per-case detail."""
    valid: dict[str, dict[str, list]] = {arm: {} for arm in ARMS}
    notes, spent = [], 0.0
    for name in CASES:
        runs, errors = read_rows(OUT_ROOT / name / "runs.jsonl"), read_rows(OUT_ROOT / name / "errors.jsonl")
        cells: dict = {}
        for row in sorted(runs, key=lambda r: r["attempt"]):
            if row["model"] != MODEL or row["arm"] not in ARMS or row["rep"] not in REPS:
                raise ValueError("run record is outside the registration")
            cells[row["arm"], row["rep"]] = row
        for arm in ARMS:
            rows = [r for (a, _), r in sorted(cells.items()) if a == arm]
            good = [r for r in rows if not r["infra_retry"] and r.get("error_kind") != "config"
                    and r["caught_at"] != "GRADER_ERROR"]
            valid[arm][name] = good
            notes.append(f"{name} {arm}: {len(good)}/{len(REPS)} valid cells, {len(rows) - len(good)} infrastructure "
                         f"or grader exclusions, {len(REPS) - len(rows)} missing")
        notes.append(f"{name}: {len(errors)} exceptions or skips logged")
        spent += sum(r["spend_usd"] for r in runs)
    print("| Case | Arm | strict_fix | First failed stage |\n|---|---|---:|---|")
    for name in CASES:
        for arm in ARMS:
            rows = valid[arm][name]
            stages = {}
            for r in rows:
                if not r["pass"]:
                    stages[r["caught_at"]] = stages.get(r["caught_at"], 0) + 1
            print(f"| {name} | {arm} | {sum(r['pass'] for r in rows)}/{len(rows)} | "
                  f"{', '.join(f'{k}x{v}' for k, v in sorted(stages.items())) or '-'} |")
    pooled = {arm: [r for name in CASES for r in valid[arm][name]] for arm in ARMS}
    base, test = ARMS
    counts = {arm: (sum(r["pass"] for r in rows), len(rows)) for arm, rows in pooled.items()}
    p = fisher(*counts[test], *counts[base])
    complete = all(n == len(REPS) * len(CASES) for _, n in counts.values())
    print(f"\nPrimary ({'confirmatory' if complete else 'exploratory: incomplete'}): pooled strict_fix {test} "
          f"{counts[test][0]}/{counts[test][1]} vs {base} {counts[base][0]}/{counts[base][1]}, two-sided Fisher "
          f"exact p={p}, alpha 0.05, {'significant' if p is not None and p < 0.05 and complete else 'not claimed'}.")
    print("\n".join(notes))
    print(f"Recorded spend for these runs: {spent:.4f} USD (shared ledger {LEDGER.relative_to(REPO)}).")
    return 0


def verify_arguments(args: argparse.Namespace) -> None:
    """The shared runner hands its parsed arguments here; any deviation from the registration is refused."""
    if (args.model != MODEL or tuple(args.arms) != ARMS or args.reps != REPS or args.temperature != TEMPERATURE
            or args.code_root.resolve() != V22 or not args.skip_on_error):
        raise ValueError("expected the registered model, temperature, arms, reps and arm-code worktree")
    if args.ledger.resolve() != LEDGER or args.cap != CAP or args.reserve_usd is not None:
        raise ValueError("use the shared ledger, the registered cap and the default reservation")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--validate-only", action="store_true", help="offline registration check, then exit")
    parser.add_argument("--summarize", action="store_true", help="pooled primary analysis from local records")
    args = parser.parse_args()
    if args.summarize:
        return summarize()
    try:
        check_registration()
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        parser.error(f"registration drift, refusing to run: {exc}")
    print("registration, source pins, arm-code and config trees, and the free oracle proofs verified", flush=True)
    if args.validate_only:
        return 0
    runner = load_runner()
    for name, (source, _) in CASES.items():
        sys.argv = [str(SHARED_RUNNER), "--model", MODEL, "--arms", *ARMS, "--reps", *map(str, REPS),
                    "--out", str(OUT_ROOT / name), "--ledger", str(LEDGER), "--temperature", str(TEMPERATURE),
                    "--cap", str(CAP), "--code-root", str(V22), "--skip-on-error"]
        code = runner.main(HERE / name, oracle=HERE / name / "oracle" / "check_policy.py", source=source,
                           preflight=verify_arguments)
        if code:
            print(f"stopped after {name} with exit code {code}; later cases were not run", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
