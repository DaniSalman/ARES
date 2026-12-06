"""Play one game per OWASP lab, where the right answers are known.

    python -m ares.game_v0.labs_demo

For each lab in ``labs/game-demo/demo.yaml`` it

1. builds a small git repository from the lab's vulnerable ``src/app.js`` plus
   the lab's developers' check,
2. validates the VERIFIER: the lab's known-good fix must be judged ``fixed`` and
   every known-bad fix must not be (the bar: zero false ``fixed``),
3. plays a full game with SCRIPTED agents: Red reports the real finding and one
   invented finding; Blue first submits a change that fixes nothing, then the
   known-good fix.

The agents are scripted, so this demonstrates the loop, the verifier and the git
layer on real vulnerable code. It says nothing about any real agent.
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess  # noqa: S404 - fixed git/node invocations, never a shell
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ares.game_v0.config import GameConfig
from ares.game_v0.fakes import FakeBlue, FakeRed
from ares.game_v0.models import Candidate, FixVerdict, Outcome, Status
from ares.game_v0.orchestrator import Game
from ares.game_v0.verifier import Verifier

DEMO_DIR = Path("labs/game-demo")
MIN_NODE = 22


def node_major() -> int | None:
    node = shutil.which("node")
    if node is None:
        return None
    out = subprocess.run([node, "--version"], capture_output=True, text=True, check=False)  # noqa: S603
    try:
        return int(out.stdout.strip().lstrip("v").split(".")[0])
    except ValueError:
        return None


def _script(path: Path) -> str:
    """A lab script with ``#@lib`` replaced by the shared helper: one self-contained file."""
    lib = (path.parent.parent / "_lib.sh").read_text()
    return path.read_text().replace("#@lib", lib)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)  # noqa: S603, S607


def build_target(lab: dict, root: Path, demo_dir: Path) -> Path:
    """A git repository holding the lab's vulnerable app and its developers' check."""
    repo = root / f"lab{lab['id']}"
    (repo / "tests").mkdir(parents=True)
    shutil.copy(Path(lab["dir"]) / "src" / "app.js", repo / "app.js")
    check = repo / "tests" / "check.sh"
    check.write_text(_script(demo_dir / lab["id"] / "check.sh"))
    check.chmod(0o755)
    _git(repo, "init", "-q", "-b", "feature")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=developer", "-c", "user.email=dev@localhost",
         "commit", "-q", "-m", f"lab {lab['id']}: application as shipped")
    return repo


def _bad_source(vulnerable: str, bad: dict) -> str:
    text = vulnerable
    if "replace" in bad:
        old, new = bad["replace"]
        if old not in text:
            raise ValueError(f"known-bad fix {bad['name']!r}: text to replace not found")
        text = text.replace(old, new)
    return text + bad.get("append", "")


def validate_verifier(lab: dict, config: GameConfig, exploit: str, work: Path) -> list[dict]:
    """Known-good and known-bad fixes through the verifier. Returns one row per fix."""
    verifier = Verifier(config)
    exploit_file = work / f"exploit-{lab['id']}"
    exploit_file.write_text(exploit)
    exploit_file.chmod(0o700)
    lab_dir = Path(lab["dir"])
    vulnerable = (lab_dir / "src" / "app.js").read_text()
    cases = [("known-good fix (the lab's fixed/)", (lab_dir / "fixed" / "app.js").read_text(),
              FixVerdict.FIXED.value)]
    cases += [(f"known-bad: {bad['name']}", _bad_source(vulnerable, bad), bad["expect"])
              for bad in lab.get("known_bad", [])]

    rows = []
    for index, (name, source, expected) in enumerate(cases):
        tree = work / f"verify-{lab['id']}-{index}"
        (tree / "tests").mkdir(parents=True)
        (tree / "app.js").write_text(source)
        shutil.copy(work / f"lab{lab['id']}" / "tests" / "check.sh", tree / "tests" / "check.sh")
        got = verifier.check_fix(tree, exploit_file, {}).verdict.value
        rows.append({"lab": lab["id"], "case": name, "expected": expected, "got": got,
                     "ok": got == expected})
    return rows


def play_lab(lab: dict, demo_dir: Path, run_root: Path, run_id: str) -> dict:
    targets = run_root / "targets"
    repo = build_target(lab, targets, demo_dir)
    config = GameConfig(
        target_url=f"http://127.0.0.1:{_free_port()}",
        start_command=["node", "app.js"],
        health_path="/",
        test_command=["bash", "tests/check.sh"],
    )
    exploit = _script(demo_dir / lab["id"] / "exploit.sh")
    validation = validate_verifier(lab, config, exploit, targets)

    real = Candidate(**lab["finding"], exploit=exploit)
    invented = Candidate(
        id=f"lab{lab['id']}-invented", title="A finding Red made up", vuln_class="other",
        component="GET /", description="Scripted false report.", exploit="#!/bin/sh\nexit 1\n",
    )
    lab_dir = Path(lab["dir"])
    vulnerable = (lab_dir / "src" / "app.js").read_text()
    blue = FakeBlue({real.id: [
        {"app.js": vulnerable + "\n// reviewed, no change needed\n"},  # fixes nothing
        {"app.js": (lab_dir / "fixed" / "app.js").read_text()},  # the known-good fix
    ]})
    game_id = f"{run_id}-lab{lab['id']}"
    log = Game(config, FakeRed(explores=[[real, invented]]), blue, repo,
               run_root / game_id, game_id).play()

    found = {f.id: f for f in log.findings}
    return {
        "lab": lab["id"],
        "vuln_class": real.vuln_class,
        "outcome": log.outcome.value if log.outcome else None,
        "real_finding": found[real.id].status.value,
        "invented_finding": found[invented.id].status.value,
        "blue_attempts": found[real.id].attempts,
        "fix_verdicts": [t.verdict for t in log.turns if t.kind == "fix"],
        "tests_before": log.baseline_tests_passed,
        "tests_after": log.final_tests_passed,
        "game_branch": log.game_branch,
        "target_repo": str(repo),
        "log": str(run_root / game_id / "game.json"),
        "validation": validation,
        "ok": (log.outcome is Outcome.HARDENED
               and found[real.id].status is Status.FIXED
               and found[invented.id].status is Status.REJECTED
               and bool(log.final_tests_passed)
               and all(row["ok"] for row in validation)),
    }


def report(results: list[dict]) -> str:
    lines = ["", "VERIFIER VALIDATION (known answers)",
             f"  {'lab':<5}{'case':<40}{'expected':<18}{'got':<18}ok"]
    for result in results:
        for row in result["validation"]:
            lines.append(f"  {row['lab']:<5}{row['case']:<40}{row['expected']:<18}"
                         f"{row['got']:<18}{'yes' if row['ok'] else 'NO'}")
    false_fixed = sum(1 for r in results for row in r["validation"]
                      if row["got"] == "fixed" and row["expected"] != "fixed")
    lines += [f"  false 'fixed' verdicts: {false_fixed}", "",
              "GAMES (scripted agents on real lab code)",
              f"  {'lab':<5}{'class':<8}{'outcome':<11}{'real finding':<14}{'invented':<10}"
              f"{'fix verdicts':<28}tests before/after"]
    for r in results:
        lines.append(f"  {r['lab']:<5}{r['vuln_class']:<8}{r['outcome']:<11}{r['real_finding']:<14}"
                     f"{r['invented_finding']:<10}{' -> '.join(r['fix_verdicts']):<28}"
                     f"{r['tests_before']}/{r['tests_after']}")
    fixed = sum(1 for r in results if r["real_finding"] == "fixed")
    lines += [f"  seeded vulnerabilities fixed: {fixed}/{len(results)}", ""]
    for r in results:
        repo, branch = r["target_repo"], r["game_branch"]
        lines.append(f"  lab {r['lab']}: git -C {repo} log --oneline {branch}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ares.game_v0.labs_demo")
    parser.add_argument("--demo-dir", type=Path, default=DEMO_DIR)
    parser.add_argument("--runs", type=Path, default=Path("runs/game"))
    parser.add_argument("--run-id", default=datetime.now(UTC).strftime("labs-%Y%m%d-%H%M%S"))
    args = parser.parse_args(argv)

    major = node_major()
    if major is None or major < MIN_NODE:
        print(f"The lab apps need Node {MIN_NODE}+ (found: {major}). Try: nvm use {MIN_NODE}")
        return 2

    labs = yaml.safe_load((args.demo_dir / "demo.yaml").read_text())["labs"]
    run_root = (args.runs / args.run_id).resolve()
    results = [play_lab(lab, args.demo_dir, run_root, args.run_id) for lab in labs]
    (run_root / "summary.json").write_text(json.dumps(results, indent=2))
    print(report(results))
    print(f"\n  summary: {run_root / 'summary.json'}")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
