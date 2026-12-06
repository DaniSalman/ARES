"""Run one game from the command line.

    python -m ares.game_v0 --config game.yaml --scenario scenario.yaml --repo PATH

Only the scripted (fake) agents can be selected here for now; real agents plug
in through :mod:`ares.game_v0.adapters`. A scenario file describes what the fake
Red "finds" and what the fake Blue "writes":

    findings:
      - {id: doc-idor, title: ..., vuln_class: idor, component: /doc,
         description: ..., exploit_file: exploits/doc.sh, variant_of: null}
    explores: [[doc-idor]]            # one list of ids per explore call
    variants: {doc-idor: [doc-v2]}    # returned by bypass after that fix
    blue:
      doc-idor:                       # one entry per attempt
        - {app.js: fixes/app.fixed.js}   # workspace path: file to copy in
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

from ares.game_v0.config import load_config
from ares.game_v0.fakes import Edit, FakeBlue, FakeRed
from ares.game_v0.models import Candidate, GameLog
from ares.game_v0.orchestrator import Game


def _load_scenario(path: Path) -> tuple[FakeRed, FakeBlue]:
    data = yaml.safe_load(path.read_text())
    base = path.parent
    found = {
        item["id"]: Candidate(
            **{k: v for k, v in item.items() if k != "exploit_file"},
            exploit=(base / item["exploit_file"]).read_text(),
        )
        for item in data.get("findings", [])
    }
    red = FakeRed(
        explores=[[found[i] for i in ids] for ids in data.get("explores", [])],
        variants={k: [found[i] for i in ids] for k, ids in data.get("variants", {}).items()},
    )
    edits: dict[str, list[Edit]] = {
        finding_id: [
            {target: None if source is None else (base / source).read_text()
             for target, source in attempt.items()}
            for attempt in attempts
        ]
        for finding_id, attempts in data.get("blue", {}).items()
    }
    return red, FakeBlue(edits)


def summary(log: GameLog) -> str:
    lines = [
        f"game {log.run_id}: {log.outcome.value if log.outcome else 'crashed'}",
        f"  branch {log.game_branch} (from {log.base_branch} @ {log.base_commit[:8]})",
        f"  rounds {log.rounds} | red calls {log.red_calls} | blue calls {log.blue_calls}",
        f"  developers' tests: before={log.baseline_tests_passed} after={log.final_tests_passed}",
    ]
    for finding in log.findings:
        commit = f" @ {finding.fixed_by[:8]}" if finding.fixed_by else ""
        origin = f" [{finding.origin}]" if finding.origin else ""
        lines.append(f"  - {finding.id}: {finding.status.value}{commit}"
                     f" (attempts {finding.attempts}){origin}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ares.game_v0", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--config", type=Path, required=True, help="game configuration (YAML)")
    parser.add_argument("--scenario", type=Path, required=True, help="fake-agent script (YAML)")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="target git repository")
    parser.add_argument("--runs", type=Path, default=Path("runs/game"), help="where logs go")
    parser.add_argument("--run-id", default=datetime.now(UTC).strftime("%Y%m%d-%H%M%S"))
    args = parser.parse_args(argv)

    red, blue = _load_scenario(args.scenario)
    run_dir = (args.runs / args.run_id).resolve()
    game = Game(load_config(args.config), red, blue, args.repo.resolve(), run_dir, args.run_id)
    log = game.play()
    print(summary(log))
    print(f"  log: {run_dir / 'game.json'}")
    return 0 if log.outcome and log.outcome.value in ("hardened", "nothing_found") else 1


if __name__ == "__main__":
    sys.exit(main())
