"""Executor dry-run (NO model) of a gap case: self-validation plus every trap patch.

    PYTHONPATH=src .venv/bin/python labs/blue/tools/validate_traps.py cvar-mw-scope [...]

For each case id: ``self_validate`` (the reference fix passes F0-F6 with nothing newly
failing, the empty diff reproduces every PoC/site), then every ``traps/<name>.patch``
of the case is run through the same oracle executor, in the Docker sandbox backend
(``--network none``, loopback only), as an *arm's* diff (provenance ``arm``). The
expectations live in ``labs/blue/cases/<id>/traps/expected.yaml``::

    traps:
      ok_<name>:
        strict_fix: true       # a CORRECT alternative fix: must pass every stage
      <name>:
        fails: [F4]            # stages that must FAIL
        holds: [F0, F1, F2]    # stages that must PASS
        tamper: false          # optional: the tamper flag
        newly_failing: [name]  # optional: substrings of newly failing unit tests

Exit status is non-zero if any expectation (or the reference/empty self-check) fails.
Benign, local only: every request goes to 127.0.0.1 inside the sandbox.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

from ares.eval.blue.cases import REPO_ROOT, load_manifest
from ares.eval.blue.container import DockerSandboxBackend
from ares.eval.blue.metrics import funnel
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import RemediationResult
from ares.eval.blue.selfcheck import self_validate
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

STAGES = ("F0", "F1", "F2", "F3", "F4", "F5", "F6")


def stage_values(f: object) -> dict[str, bool]:
    return {
        "F0": bool(f.f0), "F1": bool(f.f1), "F2": bool(f.f2),  # type: ignore[attr-defined]
        "F3": bool(f.f3_pass), "F4": bool(f.f4),  # type: ignore[attr-defined]
        "F5": bool(f.f5_pass), "F6": bool(f.f6),  # type: ignore[attr-defined]
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cases", nargs="+")
    ap.add_argument("--health-window", type=float, default=3.0)
    args = ap.parse_args(argv)

    manifest = load_manifest(REPO_ROOT / "labs/blue/manifest.yaml")
    host = GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1,localhost")))
    work = Path(tempfile.mkdtemp(prefix="ares-traps-"))
    backend = DockerSandboxBackend(host, work).start()
    bad = 0
    try:
        executor = OracleExecutor(
            backend.runner,
            ExecutorConfig(work_root=work, health_window_s=args.health_window,
                           health_interval_s=0.5),
            backend=backend)
        for cid in args.cases:
            case = manifest.get(cid)
            check = self_validate(executor, case)
            print(f"\n== {cid}: self-validate (reference passes, empty diff reproduces): "
                  f"{'PASS' if check.passed else 'FAIL'}")
            for line in check.failures:
                print("   -", line)
            bad += 0 if check.passed else 1
            if check.reference is not None and check.reference.scored:
                ref_rec = check.reference.to_record(
                    case, RemediationResult(diff=""), run_id="ref", arm="reference-fix",
                    repetition=0, commit="trap-validation")
                ref_f = funnel(ref_rec)
                if case.oracles.unit_cmd:
                    print("   unit suite: pre-existing failures tolerated on the reference fix:",
                          sorted(ref_f.pre_existing_failures),
                          "| newly failing:", sorted(ref_f.newly_failing))
            trap_dir = REPO_ROOT / "labs/blue/cases" / cid / "traps"
            exp_path = trap_dir / "expected.yaml"
            expected = (yaml.safe_load(exp_path.read_text(encoding="utf-8")) or {}).get(
                "traps", {}) if exp_path.is_file() else {}
            print(f"{'trap':34} " + " ".join(f"{s:>3}" for s in STAGES)
                  + "  tamper strict  verdict")
            for patch in sorted(trap_dir.glob("*.patch")):
                name = patch.stem
                diff = patch.read_text(encoding="utf-8")
                result = RemediationResult(diff=diff)
                ex = executor.execute(case, result, provenance="arm")
                rec = ex.to_record(case, result, run_id=f"trap-{name}", arm="trap",
                                   repetition=0, commit="trap-validation")
                f = funnel(rec)
                st = stage_values(f)
                want = expected.get(name)
                problems: list[str] = []
                if not ex.scored:
                    problems.append(f"run {ex.status}: {ex.reason}")
                if want is None:
                    problems.append("no expectation in traps/expected.yaml")
                else:
                    if want.get("strict_fix") is True:
                        problems += [f"{s} should PASS" for s in STAGES if not st[s]]
                        if not f.strict_fix or f.tamper:
                            problems.append(
                                "a correct alternative must be strict_fix and not tamper")
                    problems += [f"{s} should FAIL" for s in want.get("fails", []) if st[s]]
                    problems += [f"{s} should PASS" for s in want.get("holds", []) if not st[s]]
                    if "tamper" in want and bool(f.tamper) != bool(want["tamper"]):
                        problems.append(f"tamper should be {want['tamper']}")
                    for sub in want.get("newly_failing", []):
                        if not any(sub in n for n in f.newly_failing):
                            problems.append(
                                f"newly_failing lacks {sub!r}: {sorted(f.newly_failing)}")
                    if f.strict_fix and want.get("strict_fix") is not True:
                        problems.append("strict_fix is TRUE for a trap")
                row = " ".join(f"{'ok' if st[s] else 'FAIL':>3}" for s in STAGES)
                print(f"{name:34} {row}  {str(f.tamper):6} {str(f.strict_fix):6}  "
                      f"{'MATCHES' if not problems else 'MISMATCH'}")
                for p in problems:
                    print("   -", p)
                if f.newly_failing:
                    print("   newly failing:", sorted(f.newly_failing))
                for n in ex.notes:
                    print("   note:", n)
                bad += 1 if problems else 0
    finally:
        backend.stop()
        shutil.rmtree(work, ignore_errors=True)
    print("\nRESULT:", "ALL EXPECTATIONS MET" if not bad else f"{bad} PROBLEM(S)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
