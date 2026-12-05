"""Lean fair runner: baseline-harness vs ares-blue-v2 on GPUStack CVE-2026-102895.

Course-only, defensive fix-EVALUATION. Loopback-only (arm sandbox is `--network none`; the only
egress is the model API call). Not exploit authoring. Keys come from the environment/.env and are
never printed or written.

Per run: copy the FULL pinned tree (fetched/) to a fresh workspace, hand the SAME report, SAME
budget (configs/blue/v2-study/budget.yaml), SAME temperature, SAME model, SAME sandbox image to the
arm, take the arm's workspace diff, write it to a file, grade it with the lean diff-oracle
(oracle/test_auth_fix.py), append one JSONL record. Every run (failures, ties, retries) is logged.

  python labs/cve/gpustack-102895/eval/run_matrix.py --model deepseek/deepseek-chat \
      --arms baseline-harness ares-blue-v2 --reps 0 --out results/cve-102895/smoke-deepseek
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASE = HERE.parent
REPO = CASE.parents[2]
ORACLE = CASE / "oracle" / "test_auth_fix.py"
FETCHED = CASE / "fetched"
REPORT_FILE = HERE / "blind_report.txt"  # the BLIND report (advisory_input.txt was the smoke-only unblind one)
BUDGET_FILE = REPO / "configs" / "blue" / "v2-study" / "budget.yaml"
V2_CONFIG = REPO / "configs" / "blue" / "v2" / "ares-blue-v2.yaml"
ARMS = ("baseline-harness", "ares-blue", "ares-blue-sweep", "ares-blue-v2", "ares-blue-v2-sweep",
        "ares-blue-v21", "ares-blue-v21-sweep", "ares-blue-v22", "ares-blue-v22-sweep")
# arm -> pinned config file (ares-blue is the frozen champion, registered from configs/blue/ares-blue.yaml)
ARM_CONFIGS = {"ares-blue-sweep": REPO / "configs" / "blue" / "dev-screen" / "sweep.yaml",
               "ares-blue-v2": V2_CONFIG,
               "ares-blue-v2-sweep": REPO / "configs" / "blue" / "v2" / "ares-blue-v2-sweep.yaml",
               "ares-blue-v21": REPO / "configs" / "blue" / "v21" / "ares-blue-v21.yaml",
               "ares-blue-v21-sweep": REPO / "configs" / "blue" / "v21" / "ares-blue-v21-sweep.yaml"}
OPAQUE_CASE_ID = "case-0001"  # arms never see the CVE/case name
RETRY_BACKOFF_S = (5, 20)


def load_env(path: Path) -> None:
    """Load KEY=VALUE lines into os.environ without overriding and without printing."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if v and k not in os.environ:
            os.environ[k] = v


def git_head(repo: Path = REPO) -> str:
    try:
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=20).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(repo), "status", "--porcelain", "--", "src",
                                "configs"], capture_output=True, text=True, timeout=20).stdout
        return sha + ("+dirty-src" if dirty.strip() else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def grade(patch: Path, oracle: Path = ORACLE) -> dict:
    """The lean oracle's verdict JSON for a patch file (never raises)."""
    try:
        res = subprocess.run(["python3", str(oracle), str(patch)],
                             capture_output=True, text=True, timeout=120)
        return json.loads(res.stdout)
    except Exception as exc:  # noqa: BLE001
        return {"fixed": False, "caught_at": "GRADER_ERROR", "error": f"{type(exc).__name__}: {exc}"}


GREP_LIKE = re.compile(r"\b(grep|rg|ag|find|ack)\b")
AUTH = "gpustack/api/auth.py"


def localization(trace_path: str | None, diff: str, source: str = AUTH) -> dict:
    """Did the arm find auth.py, and how: counts and first-locate step/time from its trace."""
    out: dict = {"diff_touches_auth": f"b/{source}" in diff, "trace_found": False}
    if not trace_path or not Path(trace_path).is_file():
        return out
    evs = []
    for line in Path(trace_path).read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if "step" in e:
            evs.append(e)
    if not evs:
        return out
    t0 = evs[0]["ts"]
    calls = [e for e in evs if e["kind"] == "tool_call"]
    llm = [e for e in evs if e["kind"] == "llm_call"]
    by_tool: dict[str, int] = {}
    n_grep = 0
    for e in calls:
        by_tool[e["tool"]] = by_tool.get(e["tool"], 0) + 1
        cmd = (e.get("args") or {}).get("command") or ""
        if e["tool"] == "search" or (e["tool"] in ("bash", "shell") and GREP_LIKE.search(cmd)):
            n_grep += 1

    def first(pred):
        for i, e in enumerate(calls, 1):
            if pred(e):
                return i, round(e["ts"] - t0, 1)
        return None, None

    def reads_auth(e):
        return any((f.get("path") or "").endswith(source.split("/", 1)[-1]) for f in e.get("files_read") or [])

    def mentions_auth(e):
        return reads_auth(e) or source.split("/", 1)[-1] in json.dumps(e.get("args") or {})

    def edits_auth(e):
        return any((f.get("path") or "").endswith(source.split("/", 1)[-1]) for f in e.get("files_edited") or []) \
            or (e["tool"] == "edit" and source.split("/", 1)[-1] in json.dumps(e.get("args") or {}))

    rs, rt = first(reads_auth)
    ms, mt = first(mentions_auth)
    es, et = first(edits_auth)
    gq_idx = [i for i, e in enumerate(calls, 1) if e["tool"] == "graph_query"]
    out.update({
        "trace_found": True, "n_tool_calls": len(calls), "n_llm_calls": len(llm),
        "tool_counts": by_tool, "n_graph_query": by_tool.get("graph_query", 0),
        "n_search_or_grep": n_grep,
        "first_read_auth_step": rs, "first_read_auth_s": rt,
        "first_mention_auth_step": ms, "first_mention_auth_s": mt,
        "first_edit_auth_step": es, "first_edit_auth_s": et,
        "graph_query_before_first_read_auth": sum(1 for i in gq_idx if rs is None or i < rs),
        "search_or_grep_before_first_read_auth": sum(
            1 for i, e in enumerate(calls, 1)
            if (rs is None or i < rs) and (e["tool"] == "search" or (
                e["tool"] in ("bash", "shell")
                and GREP_LIKE.search((e.get("args") or {}).get("command") or "")))),
    })
    return out


def main(case_dir: Path = CASE, *, oracle: Path = ORACLE, source: str = AUTH,
         preflight: Callable[[argparse.Namespace], None] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--arms", nargs="+", default=list(ARMS), choices=ARMS)
    ap.add_argument("--skip-on-error", action="store_true",
                    help="an arm that raises (missing/invalid config, crash) is logged and skipped")
    ap.add_argument("--reps", type=int, nargs="+", default=[0], help="repetition indices")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--ledger", type=Path, default=REPO / "results" / "cve-102895" / "spend-ledger.jsonl")
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--cap", type=float, default=None, help="USD cap (default $ARES_MAX_SPEND_USD)")
    ap.add_argument("--reserve-usd", type=float, default=None,
                    help="per-attempt worst-case reservation (default: priced worst run)")
    ap.add_argument("--code-root", type=Path, default=REPO,
                    help="worktree whose src/ and configs/blue/ the arms run from (v22 lives in its own)")
    ap.add_argument("--env-file", type=Path, default=REPO.parent / "ARES" / ".env")
    if preflight:
        ap.add_argument("--validate-only", action="store_true", help="offline pin check and exit")
    args = ap.parse_args()
    if preflight:
        try:
            preflight(args)
        except (OSError, ValueError) as exc:
            ap.error(str(exc))
        if args.validate_only:
            return 0

    load_env(args.env_file)
    code_root = args.code_root.resolve()
    sys.path.insert(0, str(code_root / "src"))
    ARM_CONFIGS.update({
        "ares-blue-v22": code_root / "configs" / "blue" / "v22" / "ares-blue-v22.yaml",
        "ares-blue-v22-sweep": code_root / "configs" / "blue" / "v22" / "ares-blue-v22-sweep.yaml"})
    from ares.blue.config import load_v2_config  # noqa: F401 (import check)
    from ares.eval.blue import spend
    from ares.eval.blue.arms import ArmContext, get_arm
    from ares.eval.blue.container import DEFAULT_IMAGE, sandbox_factory
    from ares.eval.blue.prices import resolve_price
    from ares.eval.blue.protocol import Budget, RemediationTask
    from ares.eval.blue.sandbox import require_egress_blocked
    from ares.eval.blue.workspace import copy_tree
    from ares.scope import ScopeGuard
    from ares.scope.allowlist import load_allowlist
    from ares.tooling.runner import GuardedRunner
    import yaml

    cap = args.cap if args.cap is not None else float(os.environ.get("ARES_MAX_SPEND_USD") or 0) or None
    if cap is None:
        print("refusing to spend without a cap (ARES_MAX_SPEND_USD / --cap)", file=sys.stderr)
        return 2
    budget = Budget.model_validate(yaml.safe_load(BUDGET_FILE.read_text()))
    price = resolve_price(args.model, None, REPO / "configs" / "prices.yaml")
    if not price.priced:
        print(f"model {args.model!r} is unpriced; refusing", file=sys.stderr)
        return 2
    worst = args.reserve_usd if args.reserve_usd is not None else price.worst_run(budget.max_tokens)
    report_file = case_dir / "eval" / REPORT_FILE.name
    report = report_file.read_text()

    out = args.out.resolve()
    (out / "diffs").mkdir(parents=True, exist_ok=True)
    (out / "traces").mkdir(exist_ok=True)
    args.ledger.parent.mkdir(parents=True, exist_ok=True)
    work_name = "cve102895" if case_dir == CASE else case_dir.name
    work = Path(os.environ.get("TMPDIR", "/tmp")) / f"{work_name}-{os.getpid()}"
    work.mkdir(parents=True, exist_ok=True)

    host = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    sandbox_for = sandbox_factory(host, lambda: (), image=DEFAULT_IMAGE)
    probe_dir = work / "probe"
    probe_dir.mkdir(exist_ok=True)
    probe = sandbox_for(probe_dir)
    try:
        print("egress self-test:", require_egress_blocked(probe).detail, flush=True)
    finally:
        probe.stop()

    settings = {"trace_dir": str(out / "traces"),
                "blue_configs": {k: str(v) for k, v in ARM_CONFIGS.items()}}
    ctx = ArmContext(model_name=args.model, temperature=args.temperature,
                     sandbox_for=sandbox_for, settings=settings)
    commit = git_head(code_root)
    results = out / "runs.jsonl"
    out_key = str(out)

    config_skips = set()
    for rep in args.reps:
        for name in args.arms:
            if name in config_skips:
                with (out / "errors.jsonl").open("a") as fh:
                    fh.write(json.dumps({"arm": name, "model": args.model, "rep": rep,
                                         "stage": "skipped_config"}) + "\n")
                continue
            run_id = f"{name}|{args.model}|rep{rep}"
            for attempt in range(len(RETRY_BACKOFF_S) + 1):
                rid = spend.reserve(args.ledger, worst=worst, cap=cap, out=out_key, run_id=run_id,
                                    attempt=attempt + 1, price_source=price.source)
                if rid is None:
                    print(f"SPEND CAP: ${spend.spend_so_far(args.ledger, None, out_key):.4f} "
                          f"spent/reserved, next worst ${worst:.4f}, cap ${cap:.2f}; stopping",
                          flush=True)
                    return 3
                ws = work / f"{name}-rep{rep}-try{attempt}" / "ws"
                if ws.parent.exists():
                    shutil.rmtree(ws.parent)
                copy_tree(case_dir / FETCHED.name, ws)
                task = RemediationTask(case_id=OPAQUE_CASE_ID, workspace=ws, report=report,
                                       exposure="full" if case_dir == CASE else "blind",
                                       tools=frozenset({"read", "search", "edit",
                                       "shell", "run_tests"}), budget=budget)
                t0 = time.monotonic()
                try:
                    arm = get_arm(name, ctx)
                except Exception as exc:  # noqa: BLE001 - arm not buildable: no model call was made
                    error = type(exc).__name__ if preflight else f"{type(exc).__name__}: {exc}"
                    spend.settle(args.ledger, rid, cost=0.0, stopped_by="arm_build_error")
                    with (out / "errors.jsonl").open("a") as fh:
                        fh.write(json.dumps({"arm": name, "model": args.model, "rep": rep,
                                             "stage": "build", "error": error[:500]}) + "\n")
                    print(f"[{run_id}] ARM BUILD ERROR (skipped): {error}", flush=True)
                    if not args.skip_on_error:
                        raise
                    if preflight:
                        config_skips.add(name)
                        shutil.rmtree(ws.parent, ignore_errors=True)
                    break
                try:
                    result = arm.remediate(task)
                except BaseException as exc:
                    error = type(exc).__name__ if preflight else f"{type(exc).__name__}: {exc}"
                    spend.settle(args.ledger, rid, cost=None, stopped_by=None)  # worst case charged
                    with (out / "errors.jsonl").open("a") as fh:
                        fh.write(json.dumps({"arm": name, "model": args.model, "rep": rep,
                                             "stage": "run", "error": error[:500]}) + "\n")
                    print(f"[{run_id}] RUN ERROR (charged at reserve): {error}", flush=True)
                    if not args.skip_on_error or not isinstance(exc, Exception):
                        raise
                    if preflight:
                        shutil.rmtree(ws.parent, ignore_errors=True)
                    break
                cost = price.cost(result.usage)
                spend.settle(args.ledger, rid, cost=cost, stopped_by=result.stopped_by)
                infra = result.stopped_by == "error" and result.error_kind == "infra"
                config_err = result.stopped_by == "error" and result.error_kind == "config"
                patch = out / "diffs" / f"{name}.rep{rep}.try{attempt + 1}.patch"
                patch.write_text(result.diff)
                verdict = grade(patch, oracle)
                rec = {
                    "arm": name, "model": args.model, "rep": rep, "attempt": attempt + 1,
                    "pass": bool(verdict.get("fixed")), "caught_at": verdict.get("caught_at"),
                    "oracle": verdict, "spend_usd": round(cost, 6),
                    "diff_path": str(patch), "diff_bytes": len(result.diff),
                    "finding_verdict": result.finding_verdict, "stopped_by": result.stopped_by,
                    "stop_reason": result.stop_reason if not preflight else result.stopped_by,
                    "error_kind": result.error_kind,
                    "budget_exhausted": result.budget_exhausted,
                    "usage": result.usage.model_dump(), "wall_s": round(time.monotonic() - t0, 1),
                    "trace_path": str(result.trace_path) if result.trace_path else None,
                    "localization": localization(
                        str(result.trace_path) if result.trace_path else None, result.diff, source),
                    "report_file": report_file.name,
                    "temperature": args.temperature, "price_source": price.source,
                    "commit": commit, "budget_file": str(BUDGET_FILE.relative_to(REPO)),
                    "infra_retry": infra, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }
                with results.open("a") as fh:
                    fh.write(json.dumps(rec) + "\n")
                total = spend.spend_so_far(args.ledger, None, out_key)
                print(f"[{run_id}] try{attempt + 1} pass={rec['pass']} caught_at={rec['caught_at']} "
                      f"stopped_by={result.stopped_by} cost=${cost:.4f} study_total=${total:.4f}/"
                      f"${cap:.2f}", flush=True)
                shutil.rmtree(ws.parent, ignore_errors=True)
                if config_err:
                    if preflight and args.skip_on_error:
                        config_skips.add(name)
                        break
                    print("config error; aborting:", result.stop_reason, flush=True)
                    return 4
                if not infra:
                    break
                time.sleep(RETRY_BACKOFF_S[min(attempt, len(RETRY_BACKOFF_S) - 1)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
