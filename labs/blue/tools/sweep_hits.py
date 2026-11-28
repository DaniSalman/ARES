"""What a sweep_query would show for a regex on a case tree (NO model, no sandbox).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/sweep_hits.py cvar-write-idor cvar-role-gate

Runs the ARES ``search_files`` machinery (the one behind ``search`` and ``sweep_query``,
``complete=True``) over a copy of each case's source with a fixed regex list and prints the hit
count, plus how many of the case's vulnerable sites a hit lands on (a hit within the sweep arm's
+-5-line window of a ground-truth sink line outside the shared guard files). Pure local file
reads: nothing is started and no network is used.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from ares.blue.loop import Allowance, BudgetMeter
from ares.blue.tools.base import ToolContext
from ares.blue.tools.fs import SearchArgs, search_files
from ares.eval.blue.cases import REPO_ROOT, load_manifest
from ares.eval.blue.protocol import Budget, RemediationTask
from ares.eval.blue.workspace import case_source

REGEXES = (
    r"router\.(put|patch|delete)\(",
    r"router\.(get|post|put|patch|delete)\(",
    r"update\(",
    r"requireRole",
)
WINDOW = 5  # the sweep arm's PATCH_WINDOW


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cases", nargs="+")
    ap.add_argument("--regex", action="append", default=None,
                    help="regex to run (repeatable); default: router.* / update( / requireRole")
    args = ap.parse_args(argv)
    regexes = tuple(args.regex) if args.regex else REGEXES
    manifest = load_manifest(REPO_ROOT / "labs/blue/manifest.yaml")
    for cid in args.cases:
        case = manifest.get(cid)
        src = case_source(case, REPO_ROOT)
        sites = [s for s in case.ground_truth.sinks if not s.file.startswith("lib/")]
        print(f"\n== {cid}: {len(sites)} vulnerable-site sink ranges (outside lib/)")
        with tempfile.TemporaryDirectory(prefix="sweep-hits-") as tmp:
            ws = Path(tmp) / "ws"
            shutil.copytree(src, ws)
            pristine = Path(tmp) / "pristine"
            shutil.copytree(src, pristine)
            budget = Budget(max_tokens=100_000, max_tool_calls=100, max_wall_s=600)
            task = RemediationTask(case_id=cid, workspace=ws, report="r", exposure="blind",
                                   protected_paths=(), budget=budget)
            ctx = ToolContext(workspace=ws, pristine=pristine, task=task,
                              meter=BudgetMeter(Allowance.of(budget)))
            for rx in regexes:
                query = SearchArgs(pattern=rx, glob=None, view="raw")
                out = search_files(ctx, query, complete=True)
                hits = [(str(h["path"]), int(h["line"])) for h in (out.data or ())]
                covered = [
                    s for s in sites
                    if any(p == s.file and s.start - WINDOW <= n <= s.end + WINDOW for p, n in hits)
                ]
                print(f"  {rx:42} hits={len(hits):3}  "
                      f"sites within +-{WINDOW}: {len(covered)}/{len(sites)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
