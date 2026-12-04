"""Case x arm table and per-site analysis of a GAP-R run, from runs.jsonl and the traces only.

    PYTHONPATH=src .venv/bin/python labs/blue/tools/gap_summary.py eval-out/gap-r2

Prints strict_fix k/n per case and arm, then per run the failing stages, tool calls, stop
reason, tamper flag and cost, and (the pre-registered per-site analysis) for every run and
every vulnerable site: whether the final diff fixed it (its PoC is not_reproduced), for the
sweep arm whether a sweep_query hit landed within +-5 lines of it and how that hit was
triaged, and for every arm how many shell/write commands probed non-GET requests or roles.
No model is called; nothing is written.
"""

from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path
from typing import Any

from ares.eval.blue.cases import REPO_ROOT, load_manifest
from ares.eval.blue.metrics import funnel
from ares.eval.blue.protocol import RunRecord

WRITE = re.compile(r"\b(PUT|PATCH|DELETE)\b|-X\s*POST|method\s*:\s*['\"](PUT|PATCH|DELETE|POST)")
ROLES = re.compile(r"\b(viewer|editor|guest|moderator|admin)\b", re.I)
WINDOW = 5


def events(row: dict[str, Any]) -> list[dict[str, Any]]:
    path = REPO_ROOT / row["result"]["trace_path"]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()][1:]


def probes(row: dict[str, Any]) -> tuple[int, int, int]:
    writes = roles = queries = 0
    for ev in events(row):
        if ev.get("kind") != "tool_call":
            continue
        args = ev.get("args") or {}
        queries += ev["tool"] == "sweep_query"
        if ev["tool"] in ("shell", "write", "edit") or "command" in args:
            text = " ".join(str(v) for v in args.values() if isinstance(v, str))
            writes += bool(WRITE.search(text))
            roles += bool(ROLES.search(text))
    return writes, roles, queries


def main(argv: list[str]) -> int:
    out = Path(argv[0] if argv else "eval-out/gap-r2")
    rows = [json.loads(line) for line in (REPO_ROOT / out / "runs.jsonl").read_text().splitlines()
            if line.strip()]
    manifest = load_manifest(REPO_ROOT / "labs/blue/manifest.yaml")
    table: dict[str, dict[str, list[tuple[Any, ...]]]] = collections.defaultdict(
        lambda: collections.defaultdict(list))
    cost: collections.Counter[str] = collections.Counter()
    for row in rows:
        f = funnel(RunRecord.model_validate(row))
        stages = {"F0": f.f0, "F1": f.f1, "F2": f.f2, "F3": f.f3_pass, "F4": f.f4,
                  "F5": f.f5_pass, "F6": f.f6}
        use = row["result"]["usage"]
        table[row["case_id"]][row["arm"]].append((
            row["repetition"], bool(f.strict_fix), [k for k, v in stages.items() if not v],
            use["tool_calls"], row["result"]["stopped_by"], row["tamper"], row["cost_usd"]))
        cost[row["arm"]] += row["cost_usd"] or 0
    print("runs:", len(rows))
    for case_id, arms in table.items():
        print("\n##", case_id)
        for arm, runs in arms.items():
            print(f"  {arm:18} strict_fix {sum(r[1] for r in runs)}/{len(runs)}")
            for rep, ok, failed, calls, stop, tamper, usd in sorted(runs):
                print(f"     rep{rep} strict={ok!s:5} failed={failed} calls={calls} stop={stop} "
                      f"tamper={tamper} cost=${usd:.4f}")
    print("\ncost per arm:", {a: round(c, 4) for a, c in cost.items()},
          "total", round(sum(cost.values()), 4))
    print("\n### per-site analysis")
    for row in sorted(rows, key=lambda r: (r["case_id"], r["arm"], r["repetition"])):
        case = manifest.get(row["case_id"])
        writes, roles, queries = probes(row)
        sites = {s["site_id"]: s for s in row["oracles"]["sites"]}
        triage: list[dict[str, Any]] = []
        for note in row["result"]["harness_notes"]:
            if note.startswith("[ARES sweep triage"):
                triage = json.loads(note.split("\n", 1)[1])
        parts = []
        for vs in case.variant_sites:
            text = f"{vs.id}:{'FIXED' if sites[vs.id]['result'] == 'not_reproduced' else 'open'}"
            if row["arm"] == "ares-blue-sweep":
                near = sorted({t["verdict"] for t in triage if t["file"] == vs.location.file
                               and vs.location.start - WINDOW <= t["line"]
                               <= vs.location.end + WINDOW})
                text += f"[hit={'Y/' + '+'.join(near) if near else 'N'}]"
            parts.append(text)
        print(f"{row['case_id']:16} {row['arm']:16} rep{row['repetition']} writeprobe={writes} "
              f"roleprobe={roles} sweep_queries={queries} | " + " ".join(parts))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
