"""The v2 study lints and the dev-launcher guards (openspec add-blue-v2-budget-efficiency,
design §10.1, §10.2, §10.5; task 6.3).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_lint.py dev-launch --round N CASE_ID...
    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_lint.py confirmatory --dev-runs DIR... ID...
    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_lint.py freeze --dev-runs DIR...

No model, no Docker, nothing written. Each check returns a list of problems (empty: it passes)
and the CLI exits 1 on any:

- ``check_confirmatory_ids``: a confirmatory case id must not be in
  ``labs/blue/exposed_cases.yaml`` nor in any dev run record;
- ``check_dev_cases``: a dev run must not use a confirmatory id or a held-out id (the register
  ``labs/blue/heldout_cases.yaml``: prefixes, id patterns and opaque ids; the exposed cases it
  allows are read from ``labs/blue/exposed_cases.yaml``);
- ``check_tuning_round``: at most three tuning rounds; a fourth is refused, and so is a round
  that skips one;
- ``check_freeze``: the freeze refuses when a dev run log holds a run that
  ``labs/blue/V2_DEV_LOG.md`` does not list. The log lists each round by a machine-readable
  block (round, candidate config hash, run count and the sha256 of the sorted run ids), so no
  case name, run id or per-case row is ever written into the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
REGISTER = REPO_ROOT / "labs" / "blue" / "heldout_cases.yaml"
EXPOSED = REPO_ROOT / "labs" / "blue" / "exposed_cases.yaml"
DEV_LOG = REPO_ROOT / "labs" / "blue" / "V2_DEV_LOG.md"
MAX_ROUNDS = 3
BLOCK = re.compile(r"<!--\s*v2-dev-round:\s*(\{.*?\})\s*-->")


class Register:
    """The held-out register: path prefixes, id patterns and opaque ids, minus the allowed
    (exposed) ids."""

    def __init__(self, prefixes: list[str], patterns: list[str], ids: list[str],
                 allow: set[str]) -> None:
        self.prefixes = prefixes
        self.patterns = [re.compile(p) for p in patterns]
        self.ids = set(ids)
        self.allow = allow

    def heldout(self, ident: str) -> bool:
        """True if ``ident`` (a case id or a path) is held out and not an exposed case."""
        if ident in self.allow or any(a in ident for a in self.allow):
            return False
        if ident in self.ids:
            return True
        if any(ident.startswith(p) or p in ident for p in self.prefixes):
            return True
        return any(rx.fullmatch(ident) or rx.search(ident) for rx in self.patterns)


def exposed_ids(path: Path = EXPOSED) -> set[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(e["id"]) for e in data.get("exposed", [])}


def seen_ids(register: Path = REGISTER, exposed: Path = EXPOSED) -> set[str]:
    """Every id the earlier studies' dev work has seen: the exposed list plus the register's
    ``allow_ids`` (the private REAL-JR dev variants). None of them can be a confirmatory case."""
    data = yaml.safe_load(register.read_text(encoding="utf-8")) or {}
    return exposed_ids(exposed) | {str(i) for i in data.get("allow_ids") or ()}


def load_register(path: Path = REGISTER, exposed: Path = EXPOSED) -> Register:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    allow = exposed_ids(REPO_ROOT / data["allow_ids_from"]) if data.get("allow_ids_from") \
        else exposed_ids(exposed)
    allow |= {str(i) for i in data.get("allow_ids") or ()}  # e.g. the private dev variants
    return Register(list(data.get("prefixes") or ()), list(data.get("id_patterns") or ()),
                    [str(i) for i in data.get("ids") or ()], allow)


def run_log_case_ids(dirs: list[Path]) -> set[str]:
    """Every case id (and its ``-jr`` base) in the ``runs.jsonl`` of ``dirs``."""
    out: set[str] = set()
    for d in dirs:
        f = Path(d) / "runs.jsonl"
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    cid = str(json.loads(line)["case_id"])
                    out.add(cid)
                    out.add(re.sub(r"-jr$", "", cid))
    return out


def run_log_run_ids(d: Path) -> list[str]:
    f = Path(d) / "runs.jsonl"
    if not f.is_file():
        return []
    return [str(json.loads(ln)["run_id"]) for ln in f.read_text(encoding="utf-8").splitlines()
            if ln.strip()]


def run_ids_digest(run_ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(run_ids)).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# The checks
# --------------------------------------------------------------------------- #


def check_confirmatory_ids(confirmatory: list[str], *, exposed: set[str],
                           dev_case_ids: set[str]) -> list[str]:
    """A confirmatory id must not be exposed, must not be in any dev run record, and must be
    listed once."""
    problems: list[str] = []
    seen: set[str] = set()
    for cid in confirmatory:
        base = re.sub(r"-jr$", "", cid)
        if cid in seen:
            problems.append(f"confirmatory case {cid}: listed twice")
        seen.add(cid)
        if cid in exposed or base in exposed:
            problems.append(f"confirmatory case {cid}: is in labs/blue/exposed_cases.yaml "
                            "(a seen case cannot be a fresh one)")
        if cid in dev_case_ids or base in dev_case_ids:
            problems.append(f"confirmatory case {cid}: appears in a dev run record")
    return problems


def check_dev_cases(case_ids: list[str], *, confirmatory: list[str], register: Register
                    ) -> list[str]:
    """A dev run must not use a confirmatory or a held-out id."""
    problems: list[str] = []
    conf = set(confirmatory) | {re.sub(r"-jr$", "", c) for c in confirmatory}
    for cid in case_ids:
        if cid in conf or re.sub(r"-jr$", "", cid) in conf:
            problems.append(f"dev run on {cid}: a confirmatory case")
        elif register.heldout(cid) or register.heldout(re.sub(r"-jr$", "", cid)):
            problems.append(f"dev run on {cid}: a held-out case (labs/blue/heldout_cases.yaml)")
    return problems


def dev_rounds(log_text: str) -> list[dict[str, Any]]:
    """The machine-readable round blocks of the dev log, in order."""
    return [json.loads(m.group(1)) for m in BLOCK.finditer(log_text)]


def check_tuning_round(round_no: int, log_text: str) -> list[str]:
    """At most three tuning rounds; round N needs rounds 1..N-1 in the dev log."""
    done = [int(r["round"]) for r in dev_rounds(log_text)]
    problems: list[str] = []
    if round_no < 1:
        problems.append(f"round {round_no}: rounds start at 1")
    if round_no > MAX_ROUNDS:
        problems.append(f"round {round_no}: at most {MAX_ROUNDS} tuning rounds are allowed "
                        "(design §10.2); a fourth is refused")
    if round_no in done:
        problems.append(f"round {round_no}: already in the dev log")
    missing = [n for n in range(1, min(round_no, MAX_ROUNDS + 1)) if n not in done]
    if missing:
        problems.append(f"round {round_no}: round(s) {missing} are not in the dev log")
    if len(done) >= MAX_ROUNDS:
        problems.append(f"the dev log already holds {len(done)} rounds: tuning is over")
    return problems


def check_freeze(dev_run_dirs: list[Path], log_text: str) -> list[str]:
    """The freeze refuses when a dev run log holds a run the dev log does not list."""
    listed = {(str(r.get("run_ids_sha256")), int(r.get("runs", -1))) for r in dev_rounds(log_text)}
    problems: list[str] = []
    for d in dev_run_dirs:
        ids = run_log_run_ids(Path(d))
        if not ids:
            problems.append(f"{d}: no runs.jsonl or no runs")
            continue
        if (run_ids_digest(ids), len(ids)) not in listed:
            problems.append(
                f"{d}: the run log holds {len(ids)} run(s) that labs/blue/V2_DEV_LOG.md does "
                "not list (no round block with this run count and run-id digest); log the "
                "round, or the run is an unlogged dev run: the freeze refuses")
    if not dev_rounds(log_text):
        problems.append("labs/blue/V2_DEV_LOG.md lists no round")
    return problems


def round_block(run_dir: Path, round_no: int, config_hash: str, **gate: Any) -> str:
    """The block to append to ``V2_DEV_LOG.md`` for a finished round (aggregates only)."""
    ids = run_log_run_ids(Path(run_dir))
    body = {"round": round_no, "config_hash": config_hash, "runs": len(ids),
            "run_ids_sha256": run_ids_digest(ids), **gate}
    return f"<!-- v2-dev-round: {json.dumps(body, sort_keys=True)} -->"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    dev = sub.add_parser("dev-launch")
    dev.add_argument("--round", type=int, required=True)
    dev.add_argument("--confirmatory", nargs="*", default=[])
    dev.add_argument("cases", nargs="+")
    conf = sub.add_parser("confirmatory")
    conf.add_argument("--dev-runs", nargs="*", default=[])
    conf.add_argument("ids", nargs="+")
    frz = sub.add_parser("freeze")
    frz.add_argument("--dev-runs", nargs="+", required=True)
    args = ap.parse_args(argv)
    log = DEV_LOG.read_text(encoding="utf-8") if DEV_LOG.is_file() else ""
    problems: list[str] = []
    if args.cmd == "dev-launch":
        problems += check_dev_cases(args.cases, confirmatory=args.confirmatory,
                                    register=load_register())
        problems += check_tuning_round(args.round, log)
    elif args.cmd == "confirmatory":
        problems += check_confirmatory_ids(
            args.ids, exposed=seen_ids(),
            dev_case_ids=run_log_case_ids([Path(d) for d in args.dev_runs]))
    else:
        problems += check_freeze([Path(d) for d in args.dev_runs], log)
    for p in problems:
        print(f"REFUSED: {p}")
    if not problems:
        print("ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
