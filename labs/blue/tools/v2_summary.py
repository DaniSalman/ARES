"""The v2 study's secondary metrics (openspec add-blue-v2-budget-efficiency, design §9.2).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_summary.py RUNS_DIR [RUNS_DIR ...]

Reads runs.jsonl, the traces they point to and the evaluator sidecar ``v2_runstats.jsonl``; calls
no model and writes nothing. ONE definition per metric for ALL FIVE arms, descriptive only:
median and interquartile range per arm and stratum, never a p-value, never a claim; per-case
reading is anecdote. They support a later efficiency and cost analysis.

==========================  =====================================================================
time-to-fix                 wall seconds of a run whose delivered diff is ``strict_fix``
                            (undefined otherwise); also without ``model_s``
time to first edit          seconds from the first event, and the call index, at the first tool
                            call that changed a file (arm-agnostic: ``files_edited`` is set)
tool calls                  ``usage.tool_calls``
repeated / useless calls    trace-based, arm-agnostic: a call is REPEATED if the same tool with
                            the same normalised arguments ran earlier in the same epoch (the
                            guard's epoch rule applied after the fact: it advances at a call that
                            changed a file or a shell/bash command that is not read-only);
                            USELESS = repeated, plus an edit whose arguments leave the file
                            unchanged (``old == new``), plus a re-read of a range already read in
                            full with no change in between
tokens                      in, out, cached (``usage``)
cost                        ``cost_usd`` per run and per ``strict_fix``
time split                  ``model_s``, ``tool_s``, ``other_s`` (the sidecar)
limit stop                  kind and per-arm share
==========================  =====================================================================
"""

from __future__ import annotations

import collections
import json
import statistics
import sys
from pathlib import Path
from typing import Any

from ares.blue.tools.guard import is_read_only, normalise_command
from ares.eval.blue.metrics import funnel
from ares.eval.blue.protocol import RunRecord
from ares.eval.blue.trace import NormalizedTrace, TraceEvent

SHELL_TOOLS = {"shell", "bash"}  # ares-blue arms, the baseline's one tool
READ_ONLY_TOOLS = {"read", "read_many", "search", "list", "graph_query", "sweep_query"}
EDIT_TOOLS = {"edit", "write"}
METRICS = ("time_to_fix_s", "time_to_fix_no_model_s", "first_edit_s", "first_edit_call",
           "tool_calls", "repeated_calls", "useless_calls", "tokens_in", "tokens_out",
           "tokens_cached", "cost_usd", "model_s", "tool_s", "other_s")


def stratum(case_id: str) -> str:
    return "public" if case_id.startswith(("htb-", "XBEN-", "xben-")) else "private"


def _command(ev: TraceEvent) -> str:
    return str(ev.args.get("cmd") or ev.args.get("command") or "")


def _signature(ev: TraceEvent) -> tuple[str, str]:
    if ev.tool in SHELL_TOOLS:
        return ("shell", normalise_command(_command(ev)))
    return (str(ev.tool), json.dumps(ev.args, sort_keys=True, default=str))


def _changes_state(ev: TraceEvent) -> bool:
    """A call after which what a command would do may differ (the guard's epoch rule)."""
    if ev.files_edited:
        return True
    if ev.tool in SHELL_TOOLS:
        return not is_read_only(_command(ev))
    return False


def _covered(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    for lo, hi in sorted(spans):
        if lo <= start:
            start = max(start, hi + 1)
    return start > end


def call_counts(trace: NormalizedTrace) -> tuple[int, int]:
    """``(repeated, useless)`` calls of a trace by the one arm-agnostic definition."""
    seen: set[tuple[str, str]] = set()
    read: dict[str, list[tuple[int, int]]] = {}
    repeated = useless = 0
    for ev in trace.tool_calls:
        sig = _signature(ev)
        is_repeat = sig in seen
        noop = ev.tool in EDIT_TOOLS and ev.args.get("old") is not None \
            and ev.args.get("old") == ev.args.get("new")
        reread = False
        spans = [s for s in ev.files_read if s.start is not None and s.end is not None]
        if ev.tool not in SHELL_TOOLS and spans and all(
                _covered(read.get(s.path, []), int(s.start or 0), int(s.end or 0))
                for s in spans):
            reread = True
        if is_repeat:
            repeated += 1
        if is_repeat or noop or reread:
            useless += 1
        if _changes_state(ev):  # the epoch advances AFTER the call, as in the guard: a command
            seen.clear()  # that changes state is recorded under the new epoch, so the same
            read.clear()  # command sent again straight away is a repeat
        seen.add(sig)
        for s in spans:
            read.setdefault(s.path, []).append((int(s.start or 0), int(s.end or 0)))
    return repeated, useless


def first_edit(trace: NormalizedTrace) -> tuple[float, int] | None:
    """``(seconds since the first event, tool-call index)`` of the first call that changed a
    file, or None."""
    if not trace.events:
        return None
    t0 = trace.events[0].ts
    for i, ev in enumerate(trace.tool_calls, 1):
        if ev.files_edited:
            return max(0.0, ev.ts + ev.duration_s - t0), i
    return None


def run_metrics(rec: RunRecord, trace: NormalizedTrace | None,
                side: dict[str, Any] | None) -> dict[str, float | None]:
    """One run's metrics (None where undefined or not measured)."""
    side = side or {}
    u = rec.result.usage
    wall = side.get("wall_s") if side.get("wall_s") is not None else u.wall_s
    fixed = bool(funnel(rec).strict_fix)
    model_s = side.get("model_s")
    out: dict[str, float | None] = dict.fromkeys(METRICS)
    out.update({
        "tool_calls": float(u.tool_calls), "tokens_in": float(u.tokens_in),
        "tokens_out": float(u.tokens_out), "tokens_cached": float(u.tokens_cached),
        "cost_usd": rec.cost_usd, "model_s": model_s, "tool_s": side.get("tool_s"),
        "other_s": side.get("other_s"),
        "time_to_fix_s": float(wall) if fixed else None,
        "time_to_fix_no_model_s": (float(wall) - float(model_s))
        if fixed and model_s is not None else None,
    })
    if trace is not None:
        rep, use = call_counts(trace)
        out["repeated_calls"], out["useless_calls"] = float(rep), float(use)
        fe = first_edit(trace)
        if fe is not None:
            out["first_edit_s"], out["first_edit_call"] = fe[0], float(fe[1])
    return out


def _quartiles(values: list[float]) -> tuple[float, float, float]:
    if len(values) == 1:
        return values[0], values[0], values[0]
    q = statistics.quantiles(values, n=4, method="inclusive")
    return q[1], q[0], q[2]


def summarise(recs: list[RunRecord], traces: dict[str, NormalizedTrace],
              sidecar: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``{arm: {stratum | "all": {metric: {n, median, q1, q3}}, "limit": {...}, "fixes": ...}}``."""
    out: dict[str, Any] = {}
    for arm in sorted({r.arm for r in recs}):
        rows = [(r, run_metrics(r, traces.get(r.run_id), sidecar.get(r.run_id)))
                for r in recs if r.arm == arm]
        block: dict[str, Any] = {}
        for label in ("all", "public", "private"):
            sel = [m for r, m in rows if label == "all" or stratum(r.case_id) == label]
            if not sel:
                continue
            block[label] = {}
            for name in METRICS:
                vals = [float(m[name]) for m in sel if m[name] is not None]
                if vals:
                    med, q1, q3 = _quartiles(vals)
                    block[label][name] = {"n": len(vals), "median": med, "q1": q1, "q3": q3}
        fixes = sum(bool(funnel(r).strict_fix) for r, _ in rows)
        cost = sum(r.cost_usd + r.attempts_cost_usd for r, _ in rows)
        kinds: collections.Counter[str] = collections.Counter()
        for r, _ in rows:
            row = sidecar.get(r.run_id)
            kind = (row or {}).get("limit_kind") if row is not None else (
                "budget" if r.result.budget_exhausted else None)
            if kind:
                kinds[str(kind)] += 1
        block["limit"] = {"runs": len(rows), "by_kind": dict(kinds),
                          "share": sum(kinds.values()) / len(rows)}
        block["fixes"] = {"strict_fix": fixes, "runs": len(rows), "cost_usd": cost,
                          "cost_per_strict_fix": cost / fixes if fixes else None}
        out[arm] = block
    return out


def load_runs(dirs: list[str]) -> tuple[list[RunRecord], dict[str, NormalizedTrace],
                                        dict[str, dict[str, Any]]]:
    recs: list[RunRecord] = []
    traces: dict[str, NormalizedTrace] = {}
    side: dict[str, dict[str, Any]] = {}
    for d in dirs:
        root = Path(d)
        for line in (root / "runs.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = RunRecord.model_validate_json(line)
                recs.append(rec)
                tp = rec.result.trace_path
                if tp is not None and Path(tp).is_file():
                    traces[rec.run_id] = NormalizedTrace.read(tp)
        f = root / "v2_runstats.jsonl"
        if f.is_file():
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    side[str(row["run_id"])] = row
    return recs, traces, side


def render(summary: dict[str, Any]) -> str:
    lines = ["secondary metrics (descriptive; median [q1, q3] over n runs; no test, no claim)"]
    for arm, block in summary.items():
        lines.append(f"\n== {arm}")
        for label in ("all", "public", "private"):
            if label not in block:
                continue
            lines.append(f"  [{label}]")
            for name in METRICS:
                m = block[label].get(name)
                if m is not None:
                    lines.append(f"    {name:24} {m['median']:10.3f} [{m['q1']:.3f}, "
                                 f"{m['q3']:.3f}]  n={m['n']}")
        lim, fx = block["limit"], block["fixes"]
        lines.append(f"  limit stops: {sum(lim['by_kind'].values())}/{lim['runs']} "
                     f"({lim['share']:.0%}) {lim['by_kind']}")
        cpf = "n/a" if fx["cost_per_strict_fix"] is None else f"{fx['cost_per_strict_fix']:.4f}"
        lines.append(f"  strict_fix {fx['strict_fix']}/{fx['runs']}, cost {fx['cost_usd']:.4f} "
                     f"USD, per strict_fix {cpf}")
    return "\n".join(lines)


def main(dirs: list[str]) -> int:
    recs, traces, side = load_runs(dirs)
    print(render(summarise(recs, traces, side)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
