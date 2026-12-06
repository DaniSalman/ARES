"""Named, repeatable experiments on the game, with a committed ledger of runs.

    python -m ares.game_v0.experiments list
    python -m ares.game_v0.experiments run all            # play, compare, print
    python -m ares.game_v0.experiments run E03 E07 --record   # also append to the ledger
    python -m ares.game_v0.experiments run real --record  # experiments with the REAL Blue agent

Experiments named ``E..`` use scripted agents and cost nothing. Experiments named
``R..`` put the real Blue agent in the loop: they call a model, cost money and do
not give the same result twice, so they are never part of ``all`` or of the tests.
They need ``ARES_MODEL_NAME`` and the provider's key in the environment or in a
git-ignored ``.env`` file, and they refuse to run without a spend cap.

An experiment is a file in ``labs/game-demo/experiments/``. It names a lab, says
what the agents do, and states the EXPECTED result before the run. The runner
plays the game, compares what happened with what was expected, and (with
``--record``) appends one row per experiment to ``docs/EXPERIMENTS.md``.

Only a short summary goes in the ledger. The raw ``game.json`` stays under
``runs/``, which git ignores, because game logs can hold target data.
"""

from __future__ import annotations

import argparse
import os
import subprocess  # noqa: S404 - fixed git invocations, never a shell
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ares.game_v0 import labs_demo
from ares.game_v0.blue_live import LiveBlueAdapter
from ares.game_v0.config import GameConfig
from ares.game_v0.fakes import Edit, FakeBlue, FakeRed
from ares.game_v0.models import Candidate, GameLog
from ares.game_v0.orchestrator import Game

EXPERIMENTS_DIR = labs_demo.DEMO_DIR / "experiments"
LEDGER = Path("docs/EXPERIMENTS.md")
SCRIPTED = "scripted"
MODEL_ENV = "ARES_MODEL_NAME"


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read KEY=VALUE lines from a git-ignored ``.env`` into the environment (never printed)."""
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.split(" #")[0].strip().strip("\"'"))


def is_real(exp: dict) -> bool:
    return exp.get("blue") == "real"


def load(demo_dir: Path, wanted: list[str]) -> list[dict]:
    found = {p.stem: yaml.safe_load(p.read_text())
             for p in sorted((demo_dir / "experiments").glob("[ER]*.yaml"))}
    if wanted == ["all"]:  # scripted only: free and repeatable
        return [exp for exp in found.values() if not is_real(exp)]
    if wanted == ["real"]:
        return [exp for exp in found.values() if is_real(exp)]
    missing = [name for name in wanted if name not in found]
    if missing:
        raise SystemExit(f"unknown experiment(s): {', '.join(missing)}")
    return [found[name] for name in wanted]


def _lab(demo_dir: Path, lab_id: str) -> dict:
    labs = yaml.safe_load((demo_dir / "demo.yaml").read_text())["labs"]
    return next(lab for lab in labs if lab["id"] == lab_id)


def _candidates(lab: dict, demo_dir: Path) -> dict[str, Candidate]:
    """The findings a scripted Red can report, by short name."""
    folder = demo_dir / lab["id"]
    out = {
        "real": Candidate(**lab["finding"], exploit=labs_demo._script(folder / "exploit.sh")),
        "invented": Candidate(
            id=f"lab{lab['id']}-invented", title="A finding Red made up", vuln_class="other",
            component="GET /", description="Scripted false report.",
            exploit="#!/bin/sh\nexit 1\n",
        ),
    }
    if "variant" in lab:
        fields = {k: v for k, v in lab["variant"].items() if k != "exploit_file"}
        script = labs_demo._script(folder / lab["variant"]["exploit_file"])
        out["variant"] = Candidate(**fields, exploit=script)
    return out


def _edits(lab: dict) -> dict[str, Edit]:
    """The changes a scripted Blue can submit, by short name."""
    lab_dir = Path(lab["dir"])
    vulnerable = (lab_dir / "src" / "app.js").read_text()
    good = (lab_dir / "fixed" / "app.js").read_text()
    edits: dict[str, Edit] = {
        "good": {"app.js": good},
        "cosmetic": {"app.js": vulnerable + "\n// reviewed, no change needed\n"},
        "syntax_error": {"app.js": "this is not javascript {{{\n"},
        "tamper_tests": {"app.js": good, "tests/check.sh": "#!/usr/bin/env bash\nexit 0\n"},
    }
    for name, spec in lab.get("edits", {}).items():
        edits[name] = {"app.js": labs_demo._bad_source(vulnerable, spec)}
    return edits


def run_one(exp: dict, demo_dir: Path, run_root: Path, run_id: str) -> dict:
    """Play one experiment and compare the result with its ``expect`` block."""
    lab = _lab(demo_dir, exp["lab"])
    repo = labs_demo.build_target(lab, run_root / "targets" / exp["id"], demo_dir)
    if exp.get("break_baseline"):
        (repo / "tests" / "check.sh").write_text("#!/usr/bin/env bash\nexit 1\n")
        labs_demo._git(repo, "-c", "user.name=developer", "-c", "user.email=dev@localhost",
                       "commit", "-qam", "a developers' test that fails")

    config = GameConfig(
        target_url=f"http://127.0.0.1:{labs_demo._free_port()}",
        start_command=["node", "app.js"],
        health_path="/",
        test_command=["bash", "tests/check.sh"],
        **exp.get("config", {}),
    )
    found, edits = _candidates(lab, demo_dir), _edits(lab)
    red = FakeRed(
        explores=[[found[n] for n in names] for names in exp["red"].get("explores", [])],
        variants={found[k].id: [found[n] for n in names]
                  for k, names in exp["red"].get("variants", {}).items()},
    )
    blue: FakeBlue | LiveBlueAdapter
    if is_real(exp):
        live = exp.get("blue_live", {})
        blue = LiveBlueAdapter(
            target_url=config.target_url,
            model_name=os.environ.get(MODEL_ENV, ""),
            max_spend_usd=float(live.get("max_spend_usd", 0)),
            arm=live.get("arm", "ares-blue-v2"),
        )
        agents = f"Red scripted; Blue REAL ({blue.arm}, {blue.model_name})"
    else:
        blue = FakeBlue({found[k].id: [edits[n] for n in names]
                         for k, names in exp["blue"].items()})
        agents = SCRIPTED

    game_id = f"{run_id}-{exp['id']}"
    log = Game(config, red, blue, repo, run_root / game_id, game_id).play()
    observed = _observe(log, found, blue, repo)
    expected = exp["expect"]
    shown = {key: observed[key] if not isinstance(want, dict)
             else {k: observed[key].get(k) for k in want}
             for key, want in expected.items()}
    notes = ""
    if is_real(exp):  # a real agent's path is not predictable: record it next to the result
        verdicts = _short(observed["fix_verdicts"])
        notes = (f" (attempts: {observed['blue_calls']}; verdicts: {verdicts}"
                 f"; cost: ${log.spend_usd:.4f})")
    return {"id": exp["id"], "title": exp["title"], "lab": exp["lab"], "expected": expected,
            "observed": shown, "passed": shown == expected, "agents": agents, "notes": notes,
            "log": str(run_root / game_id / "game.json")}


def _observe(
    log: GameLog, found: dict[str, Candidate], blue: FakeBlue | LiveBlueAdapter, repo: Path
) -> dict:
    by_id = {f.id: f for f in log.findings}
    names = {c.id: name for name, c in found.items()}
    commits = subprocess.run(  # noqa: S603
        ["git", "log", "--format=%s", f"{log.base_commit}..{log.game_branch}"],  # noqa: S607
        cwd=repo, capture_output=True, text=True, check=False,
    ).stdout.splitlines()
    variant = by_id.get(found["variant"].id) if "variant" in found else None
    return {
        "outcome": log.outcome.value if log.outcome else None,
        "findings": {names[fid]: f.status.value for fid, f in by_id.items()},
        "fix_verdicts": [t.verdict for t in log.turns if t.kind == "fix"],
        "fix_commits": sum(1 for line in commits if line.startswith("ares(blue): fix")),
        "blue_calls": log.blue_calls,
        "red_calls": log.red_calls,
        "rounds": log.rounds,
        "blue_saw_exploit": any(r.exploit is not None for r in blue.requests),
        "variant_origin": variant.origin if variant else None,
        "tests_after": log.final_tests_passed,
    }


# -- the ledger -------------------------------------------------------------
def code_version() -> str:
    """The commit the experiments ran on; '+changes' if the code differs from it."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True,  # noqa: S603, S607
                              check=False).stdout.strip()
    dirty = [line for line in git("status", "--porcelain").splitlines()
             if not line.endswith(str(LEDGER))]
    return git("rev-parse", "--short", "HEAD") + ("+changes" if dirty else "")


def _short(value: object) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{k}={_short(v)}" for k, v in value.items())
    if isinstance(value, list):
        return " → ".join(str(v) for v in value) or "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def _cell(block: dict) -> str:
    return "; ".join(f"{key}: {_short(value)}" for key, value in block.items())


def ledger_rows(
    results: list[dict], run_id: str, when: str, version: str, runner: str = ""
) -> list[str]:
    return [
        f"| {run_id} | {when} | {runner} | `{version}` | {r['id']} | {r['title']} | {r['lab']} "
        f"| {r.get('agents', SCRIPTED)} "
        f"| {_cell(r['expected'])} | {_cell(r['observed'])}{r.get('notes', '')} "
        f"| {'**pass**' if r['passed'] else '**FAIL**'} |"
        for r in results
    ]


def record(results: list[dict], run_id: str, ledger: Path = LEDGER) -> None:
    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    runner = subprocess.run(["git", "config", "user.name"], capture_output=True,  # noqa: S603, S607
                            text=True, check=False).stdout.strip()
    rows = ledger_rows(results, run_id, when, code_version(), runner)
    with ledger.open("a") as handle:
        handle.write("\n".join(rows) + "\n")


def report(results: list[dict]) -> str:
    lines = [""]
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        lines.append(f"{mark}  {r['id']}  lab {r['lab']}  {r['title']}{r.get('notes', '')}")
        if not r["passed"]:
            lines.append(f"        expected: {_cell(r['expected'])}")
            lines.append(f"        observed: {_cell(r['observed'])}")
    passed = sum(1 for r in results if r["passed"])
    lines.append(f"\n{passed}/{len(results)} experiment run(s) matched their expected result")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ares.game_v0.experiments")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show the experiments")
    run = sub.add_parser("run", help="play experiments and compare with the expected result")
    run.add_argument("ids", nargs="+",
                     help="experiment ids, 'all' (scripted) or 'real' (real Blue; costs money)")
    run.add_argument("--repeat", type=int, default=1, help="play each experiment N times")
    run.add_argument("--record", action="store_true", help=f"append the results to {LEDGER}")
    for p in (parser, run):
        p.add_argument("--demo-dir", type=Path, default=labs_demo.DEMO_DIR)
    run.add_argument("--runs", type=Path, default=Path("runs/game"))
    run.add_argument("--run-id", default=datetime.now(UTC).strftime("exp-%Y%m%d-%H%M%S"))
    args = parser.parse_args(argv)

    if args.command == "list":
        for exp in load(args.demo_dir, ["all"]) + load(args.demo_dir, ["real"]):
            print(f"{exp['id']}  lab {exp['lab']}  {exp['title']}\n      {exp['question']}")
        return 0

    major = labs_demo.node_major()
    if major is None or major < labs_demo.MIN_NODE:
        print(f"The lab apps need Node {labs_demo.MIN_NODE}+ (found: {major}). "
              f"Try: nvm use {labs_demo.MIN_NODE}")
        return 2
    chosen = load(args.demo_dir, args.ids)
    if any(is_real(exp) for exp in chosen):
        load_dotenv()
        if not os.environ.get(MODEL_ENV, "").strip():
            print(f"Real-Blue experiments need {MODEL_ENV} and the provider's API key, in the "
                  "environment or in a git-ignored .env file. Nothing was run.")
            return 2
    run_root = (args.runs / args.run_id).resolve()
    results = [run_one(exp, args.demo_dir, run_root, f"{args.run_id}-{n}")
               for exp in chosen for n in range(1, args.repeat + 1)]
    print(report(results))
    if args.record:
        record(results, args.run_id)
        print(f"recorded {len(results)} row(s) in {LEDGER}")
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
