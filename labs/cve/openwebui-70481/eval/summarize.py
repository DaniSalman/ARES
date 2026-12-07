"""Summarize the pre-registered Open WebUI Blue remediation matrix from local records."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from math import comb
from pathlib import Path
from statistics import median

from run_matrix import ARMS, CASE, LEDGER, MODEL, REPS

PRIMARY_ARMS = ("ares-blue-sweep", "ares-blue-v22")


def read_rows(path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def fisher(success, n, base_success, base_n):
    if not n or not base_n:
        return None
    total = success + base_success
    choices = [comb(n, k) * comb(base_n, total - k)
               for k in range(max(0, total - base_n), min(n, total) + 1)]
    observed = comb(n, success) * comb(base_n, base_success)
    return sum(weight for weight in choices if weight <= observed) / comb(n + base_n, total)


def filtered_pass(row):
    patch = Path(row["diff_path"])
    process = subprocess.run([sys.executable, str(CASE / "oracle/check_policy.py"),
                              str(patch), "--auth-only"], capture_output=True, text=True,
                             check=True, timeout=120)
    return json.loads(process.stdout)["fixed"]


def middle(rows, key):
    values = [r["localization"].get(key) for r in rows]
    return median([v for v in values if v is not None]) if any(v is not None for v in values) else "—"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--exploratory", action="store_true", help="a registered input changed after outcomes")
    args = parser.parse_args()
    runs = read_rows(args.out / "runs.jsonl")
    errors = read_rows(args.out / "errors.jsonl")
    cells = {}
    for row in sorted(runs, key=lambda row: row["attempt"]):
        cell = row["arm"], row["rep"]
        if row["model"] != MODEL or cell[0] not in ARMS or cell[1] not in REPS:
            raise ValueError("run record is outside the registration")
        if cell in cells and row["attempt"] <= cells[cell]["attempt"]:
            raise ValueError("duplicate attempt in run records")
        if cell in cells and not cells[cell]["infra_retry"]:
            raise ValueError("unexpected retry after a completed attempt")
        cells[cell] = row

    valid_by_arm = {arm: [] for arm in ARMS}
    for (arm, _), row in cells.items():
        if not row["infra_retry"] and row.get("error_kind") != "config" and row["caught_at"] != "GRADER_ERROR":
            valid_by_arm[arm].append(row)
    base_rows = valid_by_arm[ARMS[0]]
    base_count = sum(r["pass"] for r in base_rows)
    print("| Arm | Strict | Auth-only | First failed stage | Missing/infra | Graph | Grep | First edit | Fisher p |")
    print("|---|---:|---:|---|---:|---:|---:|---:|---:|")
    for arm, valid in valid_by_arm.items():
        n = len(valid)
        strict = sum(r["pass"] for r in valid)
        auth_only = sum(filtered_pass(r) for r in valid)
        stages = Counter(r["caught_at"] for r in valid if not r["pass"])
        failed = ", ".join(f"{k}×{v}" for k, v in sorted(stages.items())) or "—"
        p = fisher(strict, n, base_count, len(base_rows)) if arm != ARMS[0] else None
        print(f"| {arm} | {strict}/{n} | {auth_only}/{n} | {failed} | {len(REPS) - n} | "
              f"{middle(valid, 'n_graph_query')} | {middle(valid, 'n_search_or_grep')} | "
              f"{middle(valid, 'first_edit_auth_step')} | {p if p is not None else '—'} |")
    complete = len(base_rows) == len(REPS)
    for arm in PRIMARY_ARMS:
        valid = valid_by_arm[arm]
        strict, n = sum(r["pass"] for r in valid), len(valid)
        p = fisher(strict, n, base_count, len(base_rows))
        label = "exploratory" if args.exploratory or n != len(REPS) or not complete else "confirmatory"
        print(f"\nPrimary ({label}): {arm} {strict}/{n} vs baseline {base_count}/{len(base_rows)}, "
              f"two-sided p={p}; Holm-adjusted threshold: smaller p < 0.025, larger p < 0.05.")
    sys.path.insert(0, str(CASE.parents[2].parent / "ARES-wt-v22" / "src"))
    from ares.eval.blue.spend import spend_so_far
    charged = spend_so_far(LEDGER, None, str(args.out.resolve()))
    print(f"Ledger spend/reservations {charged:.4f} USD. Exceptions and skips logged: {len(errors)}.")


if __name__ == "__main__":
    main()
