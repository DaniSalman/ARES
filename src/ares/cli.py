"""The ``ares`` command-line entry point.

Subcommands are stubbed until their iterations land (see docs/ITERATION_PLAN.md).
``scope-check`` is live now so the allowlist can be exercised from day one.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ares import __version__
from ares.findings import VulnClass
from ares.scope import ScopeError, ScopeGuard

if TYPE_CHECKING:
    from ares.eval.blue.protocol import Budget
    from ares.tooling.runner import GuardedRunner


def _cmd_scope_check(args: argparse.Namespace) -> int:
    guard = ScopeGuard()
    try:
        host = guard.check(args.target)
    except ScopeError as exc:
        print(f"DENIED: {exc}", file=sys.stderr)
        return 2
    print(f"ALLOWED: {args.target} -> {host}")
    print(f"(allowlist: {guard.allowlist.describe()})")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    """``ares serve``: run the offline app shell (console + descriptive scenario).

    Binds 127.0.0.1 ONLY. Serves ui/index.html and streams the descriptive
    scenario over a WebSocket; runs nothing offensive and makes no paid LLM call
    (the optional chat LLM path is off unless ARES_APP_LLM=1). Needs the ``app``
    extra: ``pip install -e ".[app]"``.
    """
    try:
        import uvicorn
    except ModuleNotFoundError:
        print(
            "'serve' needs the app extra (FastAPI + uvicorn). Install it with:\n"
            '    pip install -e ".[app]"',
            file=sys.stderr,
        )
        return 3
    host = "127.0.0.1"  # loopback only, by design — never bind a routable interface
    url = f"http://{host}:{args.port}/"
    live = os.environ.get("ARES_RED_LIVE") == "1"
    note = (
        "live Red runs ENABLED (paid model calls, Red sandbox container, RoE-scoped)"
        if live else "the agent loop is a descriptive demo; set ARES_RED_LIVE=1 for live Red runs"
    )
    print(f"ARES console on {url}  (Ctrl-C to stop; {note})")
    uvicorn.run("ares.app.server:app", host=host, port=args.port, log_level=args.log_level)
    return 0


def _cmd_run_red(args: argparse.Namespace) -> int:
    """``ares run-red``: run the CAI-backed Red agent against an in-scope target.

    Scope is checked FIRST and an out-of-scope target is refused. Without
    ``--live`` the command is a dry run: it prints what it would do and exits 0,
    so it is safe to invoke with no paid model call. ``--live`` actually drives
    CAI (a paid model call) and prints the resulting trace + findings.
    """
    guard = ScopeGuard()
    try:
        host = guard.check(args.target)
    except ScopeError as exc:
        print(f"DENIED: {exc}", file=sys.stderr)
        return 2

    # Lazy imports: `ares --help` and the offline path must not import the engine.
    from ares.red.engine import Objective, Target

    vuln_classes = tuple(VulnClass(v) for v in (args.vuln_class or ["sqli"]))
    objective = Objective(vuln_classes=vuln_classes, max_steps=args.max_steps)
    target = Target(base_url=args.target, host=host)
    model = os.environ.get("ARES_RED_MODEL", "gpt-5")

    if not args.live:
        print(f"[dry-run] would run the CAI Red engine against {args.target} (host {host})")
        print(f"  vuln classes : {', '.join(vc.value for vc in vuln_classes)}")
        print(f"  max steps    : {args.max_steps}")
        print(f"  model        : {model}")
        print("Re-run with --live to actually invoke CAI (this makes a paid model call).")
        return 0

    # --live drives the engine THROUGH the orchestrator (``run_red_live``), not a
    # bare ``engine.run()`` — so the CLI exercises the real orchestrator<->Red
    # wiring and gets its scope gate, live event stream, and confirmed->exploit
    # loop state. This is the one code path the console and the CLI share.
    import asyncio

    os.environ.setdefault("ARES_RED_LIVE", "1")  # --live means live
    trace = asyncio.run(_run_red_live_streaming(target, objective))
    _print_trace(trace)
    return 0


async def _run_red_live_streaming(target: object, objective: object) -> object:
    """Drive the Red engine through the ``Orchestrator`` and print its streamed
    trajectory live, returning the final trace.

    Subscribes to the orchestrator's broadcaster and prints each ``step``,
    ``finding``, ``scope_decision`` and ``loop_state`` event as it is emitted, so
    the CLI shows the same live run the web console does — proving the
    orchestrator<->Red connection is the actual execution path, not a stub.
    """
    import asyncio

    from ares.app.engines import build_red_engine
    from ares.app.events import EventBroadcaster
    from ares.app.orchestrator import Orchestrator

    broadcaster = EventBroadcaster()
    orch = Orchestrator(broadcaster=broadcaster, red_engine=build_red_engine())
    queue = broadcaster.subscribe()

    async def _printer() -> None:
        while True:
            e = await queue.get()
            kind = e.get("type")
            if kind == "scope_decision":
                print(f"[scope] {str(e.get('decision', '')).upper()} "
                      f"{e.get('target', '')} — {e.get('rule', '')}")
            elif kind == "step":
                first = (e.get("observation") or "").splitlines()
                tail = f"  -> {first[0][:140]}" if first else ""
                print(f"[red #{e.get('index')}] {e.get('action', '')}{tail}")
            elif kind == "finding":
                print(f"[FINDING] {str(e.get('verdict', '')).upper()} "
                      f"{e.get('vuln_class', '')} :: {e.get('title', '')}")
            elif kind == "loop_state":
                print(f"[loop] {e.get('phase', '')} — {e.get('note', '')}")
            elif kind == "log" and e.get("level") == "error":
                print(f"[error] {e.get('text', '')}", file=sys.stderr)

    printer = asyncio.create_task(_printer())
    try:
        trace = await orch.run_red_live(target, objective)
    finally:
        await asyncio.sleep(0.2)  # let the printer drain the last events
        printer.cancel()
    return trace


def _print_trace(trace: object) -> None:
    """Print an attack trace + findings, using rich when available, else plainly."""
    try:
        from rich.console import Console
        from rich.table import Table

        console = Console()
        console.rule(f"Red run: {trace.target.base_url}")
        for step in trace.steps:
            console.print(f"[bold]#{step.index}[/] {step.action}")
            if step.observation:
                console.print(f"    -> {step.observation.splitlines()[0][:160]}")
        table = Table(title="Findings")
        table.add_column("id")
        table.add_column("verdict")
        table.add_column("class")
        table.add_column("title")
        for f in trace.findings:
            table.add_row(f.id, f.verdict.value, f.vuln_class.value, f.title)
        console.print(table)
    except ModuleNotFoundError:
        print(f"=== Red run: {trace.target.base_url} ===")
        for step in trace.steps:
            print(f"#{step.index} {step.action}")
            if step.observation:
                print(f"    -> {step.observation.splitlines()[0][:160]}")
        print("--- findings ---")
        for f in trace.findings:
            print(f"{f.id}  {f.verdict.value}  {f.vuln_class.value}  {f.title}")


def _cmd_open_pr(args: argparse.Namespace) -> int:
    from ares.app.pull_requests import (
        PullRequestError,
        PullRequestPublisher,
        ReviewSelection,
    )

    head = args.head if args.head is not None else f"{args.base}-ARES"
    selection = ReviewSelection(args.base, args.base_commit, head, args.head_commit)
    publisher = PullRequestPublisher(Path.cwd(), selection)
    try:
        if not args.publish:
            repo, _, exists = publisher.prepare()
            action = "reuse" if exists else "create"
            print(
                f"{repo}: {action} {selection.head} at {selection.head_commit}"
                f", base {selection.base}"
            )
            return 0
        body = args.body_file.read_text(encoding="utf-8") if args.body_file else ""
        result = publisher.publish(args.title or "", body)
    except (PullRequestError, OSError, UnicodeError) as exc:
        print(f"Reviewed pull request failed: {exc}", file=sys.stderr)
        return 2
    state = {
        True: "no merge conflicts",
        False: "merge conflicts",
        None: "GitHub is still calculating mergeability",
    }[result.mergeable]
    print(f"{result.url} — {state} (GitHub state: {result.github_state})")
    return 0 if result.mergeable is True else 3


def _not_yet(name: str, iteration: str):
    def _run(_args: argparse.Namespace) -> int:
        print(
            f"'{name}' is not implemented yet — it lands in {iteration}.\n"
            f"See docs/ITERATION_PLAN.md and the backlog.",
            file=sys.stderr,
        )
        return 3

    return _run


def _cmd_eval_blue(args: argparse.Namespace) -> int:
    """``ares eval blue``: run the Blue evaluation, or ``--recompute`` a report offline."""
    from ares.tooling.runner import GuardedRunner

    out = Path(args.out)
    manifest = Path(args.manifest)
    runner = GuardedRunner()
    freeze: Callable[[str], bool] | None = None
    if args.freeze_tag:
        from ares.eval.blue.run import freeze_checker

        freeze = freeze_checker(args.freeze_tag, runner)
    if args.recompute:
        return _recompute(args, manifest, out, Path(args.recompute), freeze)
    if args.jobs != 1 or args.shard:
        return _run_jobs(args, manifest, out, freeze)
    return _run_blue(args, manifest, out, runner, freeze)


def _recompute(args: argparse.Namespace, manifest: Path, out: Path, runs: Path,
               freeze: Callable[[str], bool] | None) -> int:
    """``ares eval blue --recompute``: the summary from ``runs`` alone (also the last step of a
    ``--jobs`` run, over the merged ``runs.jsonl``)."""
    from ares.eval.blue import cases as blue_cases
    from ares.eval.blue import report
    from ares.eval.blue.metrics import MixedConfigError

    case_map = {}
    registry = None
    try:
        if manifest.is_file():
            public = blue_cases.load_manifest(manifest).cases
            case_map = {c.id: c for c in public}
            registry = blue_cases.case_registry(public)
            if args.private_manifest:  # held-out private cases, by opaque id
                priv = Path(args.private_manifest).expanduser()
                case_map |= {c.id: c for c in blue_cases.load_private_manifest(
                    priv, repo_root=priv.parent, public=public).cases}
    except blue_cases.ManifestError as exc:
        print(f"ares eval blue --recompute: refused: {exc}", file=sys.stderr)
        return 2
    try:
        paths = report.recompute(runs, out, cases=case_map, registry=registry,
                                 descends_from_freeze=freeze,
                                 spend_cap_usd=_max_spend(args.max_spend_usd),
                                 spend_ledger=_spend_ledger(args.spend_ledger))
    except (report.RecomputeRefusedError, MixedConfigError, ValueError) as exc:
        print(f"ares eval blue --recompute: refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
    return 0


def _shard_main(namespace: dict[str, Any], log: str) -> None:
    """The entry of one ``--jobs`` child process (``multiprocessing`` ``spawn``): the same
    ``ares eval blue`` run, over its own ``--out`` and its own cells, with its output in a log
    file. Exits with the run's return code."""
    import contextlib

    args = argparse.Namespace(**namespace)
    with Path(log).open("a", encoding="utf-8") as fh, contextlib.redirect_stdout(fh), \
            contextlib.redirect_stderr(fh):
        try:
            rc = _cmd_eval_blue(args)
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else 1
        except BaseException as exc:  # noqa: BLE001 - the parent reads the exit code and the log
            print(f"shard failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            rc = 1
    raise SystemExit(rc)


def _spawn_shards(namespaces: list[dict[str, Any]], logs: list[Path]) -> list[int]:
    """Run each shard in its own process and wait for all; their exit codes."""
    import multiprocessing as mp

    import ares.cli as cli_module  # by its package name, so a child can import the target

    ctx = mp.get_context("spawn")  # a fresh interpreter each: no shared state, no fork of a lock
    procs = [ctx.Process(target=cli_module._shard_main, args=(ns, str(lg)),
                         name=f"ares-shard-{i}")
             for i, (ns, lg) in enumerate(zip(namespaces, logs, strict=True))]
    try:
        for p in procs:
            p.start()
        for p in procs:
            p.join()
    except BaseException:  # Ctrl-C: do not leave children running (their reservations stay
        for p in procs:  # charged at the worst case, which is the fail-safe direction)
            if p.is_alive():
                p.terminate()
        for p in procs:
            p.join(10)
        raise
    return [p.exitcode if p.exitcode is not None else 1 for p in procs]


def _shard_stopped(shard_out: Path) -> str | None:
    """Why a shard stopped early (its summary's ``stopped``: the spend cap, an abort), if it did."""
    try:
        return json.loads((shard_out / "summary.json").read_text(encoding="utf-8")).get("stopped")
    except (OSError, ValueError):
        return None


def _run_jobs(args: argparse.Namespace, manifest: Path, out: Path,
              freeze: Callable[[str], bool] | None,
              spawn: Callable[[list[dict[str, Any]], list[Path]], list[int]] | None = None) -> int:
    """``ares eval blue --jobs N``: N process shards over one shared spend ledger, then one merged
    ``--out`` (see :mod:`ares.eval.blue.shards` for why processes and what is shared)."""
    from ares.eval.blue import shards

    if args.shard:  # a shard child: run the cells it owns, sequentially
        try:
            k, n = shards.parse_shard(args.shard)
        except shards.ShardError as exc:
            print(f"ABORTED: {exc}", file=sys.stderr)
            return 2
        if args.jobs != 1:
            print("ABORTED: --shard is what --jobs gives each of its processes; do not combine "
                  "them", file=sys.stderr)
            return 2
        from ares.tooling.runner import GuardedRunner

        args.shard_spec = (k, n)
        return _run_blue(args, manifest, out, GuardedRunner(), freeze)
    n = args.jobs
    if not 2 <= n <= shards.MAX_JOBS:
        print(f"ABORTED: --jobs must be between 1 and {shards.MAX_JOBS}, got {n}", file=sys.stderr)
        return 2
    if not args.split:
        print("ABORTED: --split dev|test is required for a run", file=sys.stderr)
        return 2
    problems = shards.layout_problems(out, n)
    try:  # the checks every shard would make, before any process starts
        for d in shards.shard_dirs(out, n):
            _require_ledger_outside_work_root(_spend_ledger(args.spend_ledger), d / "work")
        _blue_configs(args.blue_config)
        _require_spend_cap(_model_name(args.model), _budget(args), _max_spend(args.max_spend_usd),
                           args.allow_unpriced)
    except ValueError as exc:
        problems.append(str(exc))
    if problems:
        print("ABORTED: " + "; ".join(problems), file=sys.stderr)
        return 2
    dirs = shards.shard_dirs(out, n)
    base = {k: v for k, v in vars(args).items() if k != "func"}
    namespaces, logs = [], []
    for k, d in enumerate(dirs):
        d.mkdir(parents=True, exist_ok=True)
        namespaces.append({**base, "jobs": 1, "shard": f"{k}/{n}", "out": str(d)})
        logs.append(d / "shard.log")
    codes = (spawn or _spawn_shards)(namespaces, logs)
    summary = {"jobs": n, "shards": [
        {"dir": str(d), "exit_code": c, "log": str(lg), "stopped": _shard_stopped(d)}
        for d, c, lg in zip(dirs, codes, logs, strict=True)]}
    try:
        merged = shards.merge_shards(out, dirs)
    except shards.ShardError as exc:
        print(f"ABORTED: shard merge refused: {exc}", file=sys.stderr)
        return 2
    (out / shards.JOBS_FILE).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    bad = [c for c in codes if c != 0]
    for sh in summary["shards"]:
        if sh["stopped"]:
            print(f"shard {sh['dir']}: {sh['stopped']}", file=sys.stderr)
    if bad:
        print(f"{len(bad)} of {n} shard(s) did not finish cleanly (exit codes {codes}); see "
              f"{out / shards.JOBS_FILE} and the shard.log files. The merged --out holds the runs "
              "of every shard that scored them.", file=sys.stderr)
    if not merged.read_text(encoding="utf-8").strip():
        return max(bad) if bad else 0
    rc = _recompute(args, manifest, out, merged, freeze)
    return rc if rc != 0 else (max(bad) if bad else 0)


def _head_commit(runner: GuardedRunner) -> str:
    """``git rev-parse HEAD`` of the working tree (run through GuardedRunner)."""
    import shutil

    res = runner.run([shutil.which("git") or "git", "rev-parse", "HEAD"], target="localhost",
                     timeout=30)
    commit = res.stdout.strip()
    if res.returncode != 0 or not commit:
        raise SystemExit("cannot determine the code commit (git rev-parse HEAD); pass --commit")
    # Validator M4-LOW: a run from a tree with uncommitted changes to tracked files did
    # not run that commit's code; it is recorded as <sha>+dirty, so selection and the
    # freeze-tag check never mistake it for the clean commit.
    st = runner.run([shutil.which("git") or "git", "status", "--porcelain",
                     "--untracked-files=no"], target="localhost", timeout=30)
    if st.returncode != 0 or st.stdout.strip():
        commit += "+dirty"
    return commit


def _blue_configs(path: str | None) -> dict[str, Any]:
    """``--blue-config``: one BlueConfig YAML, or a directory of them, keyed by arm."""
    if not path:
        return {}
    from ares.blue.config import ConfigError, load_config

    p = Path(path)
    files = sorted(f for f in p.glob("*.yaml") if f.name != BUDGET_FILE) if p.is_dir() else [p]
    if not files:
        raise ValueError(f"--blue-config: no *.yaml in {p}")
    out: dict[str, Any] = {}
    try:
        for f in files:
            config = load_config(f)
            if config.arm in out:
                raise ValueError(f"--blue-config: two configs for {config.arm} in {p}")
            out[config.arm] = config
    except ConfigError as exc:
        raise ValueError(str(exc)) from exc
    return out


BUDGET_FILE = "budget.yaml"  # a pre-registered budget next to the BlueConfigs


def _budget_file(args: argparse.Namespace) -> Path | None:
    """``--budget``, else a ``budget.yaml`` in the ``--blue-config`` directory."""
    if args.budget:
        return Path(args.budget)
    if args.blue_config and Path(args.blue_config).is_dir():
        f = Path(args.blue_config) / BUDGET_FILE
        return f if f.is_file() else None
    return None


def _budget(args: argparse.Namespace) -> Budget:
    """The per-case budget; with retest off it has no retest calls at all (as run_eval, N2).

    A budget file (``--budget``, or ``budget.yaml`` next to the ``--blue-config``
    files, e.g. ``configs/blue/dev-screen/budget.yaml``) is the pre-registered budget:
    it wins over the ``--max-*`` flags, and giving both is refused.
    """
    import yaml

    from ares.eval.blue.protocol import Budget

    path = _budget_file(args)
    if path is not None:
        flags = [f for f in ("max_tokens", "max_tool_calls", "max_wall_s")
                 if getattr(args, f) is not None]
        if flags:
            raise ValueError(f"budget file {path} and --{flags[0].replace('_', '-')} both "
                             "given: the budget is pre-registered in the file")
        try:
            budget = Budget.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except Exception as exc:  # noqa: BLE001 - any read/parse/validation problem
            raise ValueError(f"invalid budget file {path}: {exc}") from exc
        return budget if args.retest else budget.model_copy(update={"max_retest_calls": 0})
    return Budget(max_tokens=args.max_tokens or 200_000,
                  max_tool_calls=args.max_tool_calls or 100,
                  max_wall_s=args.max_wall_s or 1800.0,
                  **({} if args.retest else {"max_retest_calls": 0}))


def _select_cases(cases: tuple[Any, ...], spec: str | None) -> tuple[Any, ...]:
    """``--cases a,b``: only those case ids (after ``--split``); an unknown id is refused."""
    if not spec:
        return cases
    wanted = [c.strip() for c in spec.split(",") if c.strip()]
    known = {c.id for c in cases}
    missing = [c for c in wanted if c not in known]
    if missing:
        raise ValueError(f"--cases: not in the manifest (after --split): {', '.join(missing)}")
    return tuple(c for c in cases if c.id in set(wanted))


def _model_name(flag: str) -> str:
    """``--model``, else ``ARES_MODEL_NAME``, else empty (surrounding space removed)."""
    return (flag or os.environ.get("ARES_MODEL_NAME", "")).strip()


def _max_spend(flag: float | None) -> float | None:
    """``--max-spend-usd``, else ``ARES_MAX_SPEND_USD``, else no cap."""
    if flag is not None:
        value = flag
    else:
        raw = os.environ.get("ARES_MAX_SPEND_USD", "").strip()
        if not raw:
            return None
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"ARES_MAX_SPEND_USD is not a number: {raw!r}") from exc
    if not math.isfinite(value) or value <= 0:  # QA6-2: NaN would never stop a run
        raise ValueError(f"the spend cap must be a finite, positive amount, got {value}")
    return value


DEFAULT_SPEND_LEDGER = Path("~/.ares/spend.jsonl")


def _spend_ledger(flag: str | None) -> Path:
    """N2/QA5-5: ``--spend-ledger``, else ``ARES_SPEND_LEDGER``, else the user-level
    ``~/.ares/spend.jsonl``: one ledger for every invocation, whatever its --out, and
    for every clone or git worktree of the repository (a per-checkout default would
    give each worktree its own cap)."""
    raw = flag or os.environ.get("ARES_SPEND_LEDGER", "").strip()
    return (Path(raw) if raw else DEFAULT_SPEND_LEDGER).expanduser().resolve()  # QA6-1


def _require_ledger_outside_work_root(ledger: Path, work_root: Path) -> None:
    """QA8-5: refuse a spend ledger that resolves inside the run's work root. Model-run
    code (the arm's shell, the oracles) can write the work root, so a ledger there
    could be edited or deleted to reset the cap; the cap's ledger must live outside it."""
    ledger, work_root = ledger.resolve(), work_root.resolve()
    if ledger == work_root or ledger.is_relative_to(work_root):
        raise ValueError(f"the spend ledger {ledger} is inside the run's work root "
                         f"{work_root}, which sandboxed code can write: point "
                         "--spend-ledger / ARES_SPEND_LEDGER outside it")


def _require_spend_cap(model: str, budget: Budget, cap: float | None,
                       allow_unpriced: bool = False) -> None:
    """QA6-M2/QA7-1: fail closed. A run on a priced model (one that costs real money)
    needs a spend cap (--max-spend-usd / ARES_MAX_SPEND_USD). A model with no price
    (not in configs/prices.yaml nor litellm's map) is refused unless it is free/local
    (``ollama/``, the fakes, or no model) or ``--allow-unpriced`` is given; then a cap
    is still required and the run is estimated at the dearest pinned price."""
    from ares.eval.blue.prices import is_free_model, resolve_price

    if is_free_model(model):
        return
    price = resolve_price(model, allow_unpriced=allow_unpriced)
    if not price.priced:
        raise ValueError(
            f"{model.strip()!r} has no price (configs/prices.yaml, litellm) and is not a "
            "free/local model: add its prices, or pass --allow-unpriced with a spend cap "
            "(it is then estimated at the dearest pinned price)")
    if cap is None and price.worst_run(budget.max_tokens) > 0:
        raise ValueError(
            f"{model.strip()!r} is a priced model ({price.source}) and no spend cap is set: "
            "pass --max-spend-usd or set ARES_MAX_SPEND_USD (refusing to spend without a cap)")


_ENV_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INLINE_COMMENT = re.compile(r"\s+#.*$")


def _env_value(raw: str) -> str:
    """The value of one ``KEY=VALUE`` line (``raw`` is everything after the ``=``).

    A quoted value keeps its content (a closing quote followed by an optional
    `` # comment`` ends it); an unquoted value loses an inline `` # comment`` (QA7-2,
    as dotenv and compose do), so a commented API key or cap line is not silently a
    different value."""
    value = raw.strip()
    if value[:1] in ("'", '"'):
        q = value[0]
        end = value.find(q, 1)
        rest = value[end + 1:]
        if end > 0 and (not rest.strip() or rest[:1].isspace() and rest.lstrip()[:1] == "#"):
            return value[1:end]
        if len(value) >= 2 and value[-1] == q:
            return value[1:-1]
    return _INLINE_COMMENT.sub("", raw).strip()


def load_env_file(path: Path) -> list[str]:
    """``--env-file``: read ``KEY=VALUE`` lines into the environment of THIS process
    only, never through a shell (no expansion, no command substitution). A variable
    already set wins. Comments, blank lines and an ``export`` prefix are allowed;
    one pair of matching quotes is stripped, and an inline `` # comment`` after an
    unquoted value is dropped. The file is read as UTF-8 and tolerates a BOM (QA7-3).
    The WHOLE file is parsed and every line validated before any variable is set, so
    a malformed line partway through leaves the environment untouched (fail closed).
    Returns the keys set (values are never printed or logged). The offline guards of
    :mod:`ares` are re-applied afterwards, so a file cannot switch LangSmith tracing on."""
    import ares

    pairs: list[tuple[str, str]] = []
    for i, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not _ENV_KEY.fullmatch(key):
            raise ValueError(f"{path}:{i}: not a KEY=VALUE line")  # the line is not echoed
        pairs.append((key, _env_value(value)))
    keys: list[str] = []
    for key, value in pairs:
        if key not in os.environ:
            os.environ[key] = value
            keys.append(key)
    ares.force_offline()
    return keys


def _run_blue(args: argparse.Namespace, manifest: Path, out: Path, runner: GuardedRunner,
              freeze: Callable[[str], bool] | None) -> int:
    from ares.eval.blue import cases as blue_cases
    from ares.eval.blue.backend import ProvenanceError
    from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
    from ares.eval.blue.protocol import BASE_TOOLS
    from ares.eval.blue.run import EvalAbortedError, RunConfig, run_eval
    from ares.eval.blue.sandbox import SandboxError, available_runtime
    from ares.eval.blue.v2_runstats import load_runstats_config

    repo_root = blue_cases.REPO_ROOT
    if args.private_manifest:
        # A private-only run (the held-out cases, by opaque id): their files live outside
        # this repository, so the oracle executor and the sandbox backend are rooted at
        # the private manifest's directory, and the run records must go there too.
        private = Path(args.private_manifest).expanduser()
        repo_root = private.parent.resolve()
        if not private.is_file():
            print(f"ABORTED: private manifest not found: {private}", file=sys.stderr)
            return 2
        if out.resolve().is_relative_to(blue_cases.REPO_ROOT):
            print("ABORTED: a private-manifest run must write --out outside the repository "
                  "(its records and traces stay private)", file=sys.stderr)
            return 2
        try:
            cases = blue_cases.load_private_manifest(private, repo_root=repo_root).cases
        except blue_cases.ManifestError as exc:
            print(f"ABORTED: {exc}", file=sys.stderr)
            return 2
    else:
        if not manifest.is_file():
            print(f"ABORTED: Blue manifest not found: {manifest} (corpus tasks 4.1+)",
                  file=sys.stderr)
            return 2
        cases = blue_cases.load_manifest(manifest).cases
    if not args.split:  # N7: never an implicit "every split" run
        print("ABORTED: --split dev|test is required for a run", file=sys.stderr)
        return 2
    cases = tuple(c for c in cases if c.split == args.split)
    if any(c.split == "test" for c in cases) and freeze is None:
        print("ABORTED: test-split cases need --freeze-tag (HEAD must descend from it)",
              file=sys.stderr)
        return 2
    try:
        cases = _select_cases(cases, args.cases)
    except ValueError as exc:
        print(f"ABORTED: {exc}", file=sys.stderr)
        return 2

    try:
        _require_ledger_outside_work_root(_spend_ledger(args.spend_ledger),
                                          out / "work")
        blue_configs = _blue_configs(args.blue_config)
        max_spend = _max_spend(args.max_spend_usd)
        budget = _budget(args)
        _require_spend_cap(_model_name(args.model), budget, max_spend, args.allow_unpriced)
        runstats = load_runstats_config(Path(args.runstats)) if args.runstats else None
    except ValueError as exc:
        print(f"ABORTED: {exc}", file=sys.stderr)
        return 2
    runtime = available_runtime()
    if runtime != "docker":
        print("ABORTED: no sandbox backend: " + (
            f"{runtime} found, but only the docker backend is implemented" if runtime
            else "no container runtime (docker) available"), file=sys.stderr)
        return 3
    tools = set(BASE_TOOLS) | ({"retest"} if args.retest else set()) | (
        {"code_graph"} if args.code_graph else set())
    cfg = RunConfig(
        arms=tuple(a for a in args.arms.split(",") if a),
        budget=budget,
        commit=args.commit or _head_commit(runner),
        exposures=tuple(e for e in args.exposure.split(",") if e),  # type: ignore[arg-type]
        tools=frozenset(tools),
        repetitions=args.repetitions,
        confirmatory_budget_file=(Path(args.confirmatory_budget) if args.confirmatory_budget
                                  else None),
        model_name=_model_name(args.model),
        allow_unpriced=args.allow_unpriced,
        temperature=args.temperature,
        max_spend_usd=max_spend,
        spend_ledger=_spend_ledger(args.spend_ledger),
        runstats=runstats,
        rotate_arms=args.rotate_arms,
        shard=getattr(args, "shard_spec", None),
    )
    from ares.eval.blue.arms import ArmContext
    from ares.eval.blue.compose import is_compose_case
    from ares.eval.blue.container import DockerSandboxBackend, egress_check, sandbox_factory
    from ares.eval.blue.run import CurrentTask

    kinds = {is_compose_case(c, repo_root) for c in cases}
    if kinds == {True, False}:
        print("ABORTED: the selection mixes compose and single-container cases; run each "
              "kind in its own invocation (--cases)", file=sys.stderr)
        return 2
    if kinds == {True}:
        if cfg.shard is not None:
            print("ABORTED: compose cases do not run with --jobs (their project names and host "
                  "ports are shared between processes); run them in one process", file=sys.stderr)
            return 2
        return _run_blue_compose(args, cases, cfg, out, runner, freeze, blue_configs,
                                 repo_root)

    # Every arm's shell, every oracle on an arm's diff, and every retest run in
    # --network none containers (task 3.8); the egress self-test runs first (3.9).
    work_root = (out / "work").resolve()
    current = CurrentTask()
    make_sandbox = sandbox_factory(runner, current.protected_paths, image=args.sandbox_image)
    backend = DockerSandboxBackend(runner, work_root, image=args.sandbox_image,
                                   repo_root=repo_root)
    context = ArmContext(sandbox_for=make_sandbox,
                         settings={"blue_configs": blue_configs} if blue_configs else {})
    try:
        backend.start()
        executor = OracleExecutor(backend.runner,
                                  ExecutorConfig(work_root=work_root, repo_root=repo_root),
                                  backend=backend)
        check = egress_check(backend, sandbox_factory(runner, lambda: (),
                                                      image=args.sandbox_image),
                             work_root / "egress-probe")
        paths = run_eval(cases, cfg, executor=executor, egress_check=check, out_dir=out,
                         arm_context=context, descends_from_freeze=freeze, current=current)
    except (SandboxError, EvalAbortedError, ProvenanceError) as exc:
        print(f"ABORTED before or during scored runs: {exc}", file=sys.stderr)
        return 3
    finally:
        backend.stop()
    print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
    return 0


def _run_blue_compose(args: argparse.Namespace, cases: Sequence[Any], cfg: Any, out: Path,
                      runner: GuardedRunner, freeze: Callable[[str], bool] | None,
                      blue_configs: dict[str, Any], repo_root: Path) -> int:
    """``ares eval blue`` on compose cases (add-compose-sandbox-backend): the arm's
    shell in a ``--network none`` sandbox, every oracle through the compose backend.
    ``repo_root`` is where the cases' files live: the repository for a public run, the
    private manifest's directory for a ``--private-manifest`` run."""
    from ares.eval.blue.arms import ArmContext
    from ares.eval.blue.backend import ProvenanceError
    from ares.eval.blue.compose import (
        ComposeOracleExecutor,
        ComposeSandboxBackend,
        compose_egress_check,
        compose_sandbox_factory,
        load_pins,
    )
    from ares.eval.blue.container import claim_work_root
    from ares.eval.blue.oracles import ExecutorConfig
    from ares.eval.blue.run import CurrentTask, EvalAbortedError, run_eval
    from ares.eval.blue.sandbox import SandboxError

    work_root = (out / "work").resolve()
    current = CurrentTask()
    try:
        claim_work_root(repo_root, work_root)
        backend = ComposeSandboxBackend(runner, work_root, probe_image=args.sandbox_image,
                                        base_pins=load_pins(Path(args.compose_base_pins)))
        executor = ComposeOracleExecutor(
            backend, ExecutorConfig(work_root=work_root, repo_root=repo_root))
        make_sandbox = compose_sandbox_factory(runner, current.protected_paths,
                                               image=args.sandbox_image)
        context = ArmContext(sandbox_for=make_sandbox,
                             settings={"blue_configs": blue_configs} if blue_configs else {})
        check = compose_egress_check(backend, compose_sandbox_factory(
            runner, lambda: (), image=args.sandbox_image), work_root / "egress-probe")
        paths = run_eval(cases, cfg, executor=executor, egress_check=check, out_dir=out,
                         arm_context=context, descends_from_freeze=freeze, current=current)
    except (SandboxError, EvalAbortedError, ProvenanceError, ValueError) as exc:
        print(f"ABORTED before or during scored runs: {exc}", file=sys.stderr)
        return 3
    print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ares", description="ARES dual-agent security loop.")
    p.add_argument("--version", action="version", version=f"ares {__version__}")
    p.add_argument("--env-file", default=None, metavar="PATH",
                   help="Load KEY=VALUE lines (e.g. .env) into this process only; set "
                        "variables win. Parsed, never sourced by a shell.")
    sub = p.add_subparsers(dest="command", required=True)

    sc = sub.add_parser("scope-check", help="Check whether a target is in authorized scope.")
    sc.add_argument("target", help="URL or host[:port] to check.")
    sc.set_defaults(func=_cmd_scope_check)

    sv = sub.add_parser("serve", help="Serve the offline operator console + scenario (app extra).")
    sv.add_argument("--port", type=int, default=8787, help="Loopback port (default 8787).")
    sv.add_argument("--log-level", default="info",
                    help="uvicorn log level (default info).")
    sv.set_defaults(func=_cmd_serve)

    rr = sub.add_parser("run-red", help="Run the CAI-backed Red agent against a target.")
    rr.add_argument("target", help="Target URL or host[:port] (must be in authorized scope).")
    rr.add_argument(
        "--vuln-class",
        action="append",
        choices=[vc.value for vc in VulnClass],
        help="Vulnerability class to look for (repeatable; default: sqli).",
    )
    rr.add_argument("--max-steps", type=int, default=40,
                    help="Max agent turns (maps to CAI_MAX_TURNS; default 40).")
    rr.add_argument("--live", action="store_true",
                    help="Actually invoke CAI (paid model call). Omit for a safe dry run.")
    rr.set_defaults(func=_cmd_run_red)

    pr = sub.add_parser("open-pr", help="Plan or publish a PR for an operator-reviewed fix set.")
    pr.add_argument("--base", required=True, help="Existing base branch on origin.")
    pr.add_argument("--base-commit", required=True, help="Exact base commit used during review.")
    pr.add_argument("--head", help="GitHub branch for the reviewed fixes (default BASE-ARES).")
    pr.add_argument("--head-commit", required=True, help="Exact tested commit to publish.")
    pr.add_argument("--publish", action="store_true", help="Push the head and open the PR.")
    pr.add_argument("--title", help="Pull request title (required with --publish).")
    pr.add_argument("--body-file", type=Path, help="Optional Markdown pull request description.")
    pr.set_defaults(func=_cmd_open_pr)


    rb = sub.add_parser("run-blue", help="Run the Blue agent (Iteration 2).")
    rb.set_defaults(func=_not_yet("run-blue", "Iteration 2"))

    rl = sub.add_parser("run-loop", help="Run the full exploit->patch->re-test loop (Iteration 2).")
    rl.set_defaults(func=_not_yet("run-loop", "Iteration 2"))

    ev = sub.add_parser("eval", help="Run an evaluation harness.")
    ev.set_defaults(func=_not_yet("eval", "Iteration 3"))
    ev_sub = ev.add_subparsers(dest="eval_command")
    eb = ev_sub.add_parser("blue", help="Blue remediation evaluation (add-blue-eval-protocol).")
    eb.add_argument("--recompute", metavar="RUNS_JSONL",
                    help="Recompute the summary offline from run records; runs nothing.")
    eb.add_argument("--manifest", default="labs/blue/manifest.yaml")
    eb.add_argument("--private-manifest", default=None, metavar="YAML",
                    help="A private manifest (outside the repo; paths relative to its "
                         "directory) whose cases are registered by opaque id in "
                         "labs/blue/private_cases.yaml. With --recompute: add those cases "
                         "to the public ones. Without it: a PRIVATE-ONLY run of those "
                         "cases (public cases run in a separate invocation; --out must be "
                         "outside the repository).")
    eb.add_argument("--out", default="eval-out/blue")
    eb.add_argument("--arms", default="ares-blue-single")
    eb.add_argument("--exposure", default="blind", help="blind, full, or blind,full")
    eb.add_argument("--retest", action="store_true", help="Turn the retest tool on.")
    eb.add_argument("--code-graph", action="store_true", help="Turn the code_graph tool on.")
    eb.add_argument("--repetitions", type=int, default=3)
    eb.add_argument("--split", choices=("dev", "test"),
                    help="Required for a run (N7): which split to evaluate. A test-split "
                         "run also needs --freeze-tag, with HEAD descending from it.")
    eb.add_argument("--cases", default=None, metavar="ID[,ID...]",
                    help="Only these case ids (applied after --split).")
    eb.add_argument("--budget", default=None, metavar="YAML",
                    help="Pre-registered per-run budget file (default: budget.yaml in the "
                         "--blue-config directory, e.g. configs/blue/dev-screen/budget.yaml).")
    eb.add_argument("--confirmatory-budget", default=None, metavar="YAML",
                    help="The pre-registered confirmatory budget file a test-split run must match "
                         "(default: configs/blue/dev-screen/budget.yaml). The v2 confirmatory "
                         "study names its own pinned budget here; the run's budget must still "
                         "hash equal to this file's.")
    eb.add_argument("--max-tokens", type=int, default=None, help="default 200000")
    eb.add_argument("--max-tool-calls", type=int, default=None, help="default 100")
    eb.add_argument("--max-wall-s", type=float, default=None, help="default 1800")
    eb.add_argument("--model", default="", help="Model name (default: $ARES_MODEL_NAME).")
    # default = protocol.SHARED_TEMPERATURE (kept literal so the parser stays import-light; tested)
    eb.add_argument("--temperature", type=float, default=0.7,
                    help="Sampling temperature shared by every arm (pre-registered 0.7).")
    eb.add_argument("--blue-config", default=None, metavar="YAML_OR_DIR",
                    help="BlueConfig for the arms: one configs/blue/*.yaml, or a directory "
                         "of them (one per arm).")
    eb.add_argument("--max-spend-usd", type=float, default=None,
                    help="Stop cleanly before a run would push the model spend over this "
                         "(default: $ARES_MAX_SPEND_USD, else no cap).")
    eb.add_argument("--allow-unpriced", action="store_true",
                    help="Run a model that has no price (QA7-1): a spend cap is still "
                         "required and the run is estimated at the dearest pinned price.")
    eb.add_argument("--spend-ledger", default=None, metavar="JSONL",
                    help="The global spend ledger the cap applies to, across --out "
                         "directories and worktrees (default: $ARES_SPEND_LEDGER, else "
                         "~/.ares/spend.jsonl).")
    eb.add_argument("--runstats", default=None, metavar="CEILINGS_YAML",
                    help="v2 study: write the per-run sidecar v2_runstats.jsonl (model/tool/other "
                         "seconds, cost, limit kind) for EVERY arm and enforce the per-run cost "
                         "ceiling in this file (configs/blue/v2-study/ceilings.yaml).")
    eb.add_argument("--rotate-arms", action="store_true",
                    help="v2 study: within each (case, repetition) cell run the arms in a rotation "
                         "of --arms by the cell index (interleaving, design 2.5).")
    eb.add_argument("--jobs", type=int, default=1, metavar="N",
                    help="Run N shard processes in parallel (2 to 4): each owns the cells "
                         "(case, exposure, repetition) with index = K mod N, with its own --out "
                         "directory (<out>/shards/), oracle container and sandboxes, over ONE "
                         "shared spend ledger (a reservation is admitted only if settled + all "
                         "outstanding reservations + its worst case <= the cap). The shards' "
                         "runs are merged into --out and the summary recomputed. Not for compose "
                         "cases. Default 1: the sequential run.")
    eb.add_argument("--shard", default=None, metavar="K/N",
                    help="What --jobs gives each of its processes: run only the cells with index "
                         "= K mod N (use --jobs, not this, unless you merge the --out "
                         "directories yourself).")
    eb.add_argument("--sandbox-image", default="ares-blue-sandbox:py3.12-node24",
                    help="The sandbox image (build: python -m ares.eval.blue.container build).")
    eb.add_argument("--compose-base-pins", default="eval-out/compose-base-pins.json",
                    metavar="JSON",
                    help="Base-image id pins for compose cases: a machine-local file derived "
                         "from the tracked lock labs/xben/base-images.lock.json. Written by "
                         "the online prebuild (python -m ares.eval.blue.compose prebuild "
                         "JSON CASE_DIR...), or rebuilt offline from the lock, failing "
                         "closed on a digest mismatch (python -m ares.eval.blue.xben_verify "
                         "pins JSON).")
    eb.add_argument("--commit", default=None,
                    help="Code commit recorded on every run (default: git rev-parse HEAD).")
    eb.add_argument("--freeze-tag", help="Flag test-split runs not descending from this tag.")
    eb.set_defaults(func=_cmd_eval_blue)

    es = ev_sub.add_parser("spend", help="Inspect or reconcile the spend ledger.")
    es.add_argument("--spend-ledger", default=None, metavar="JSONL",
                    help="Default: $ARES_SPEND_LEDGER, else ~/.ares/spend.jsonl.")
    es_sub = es.add_subparsers(dest="spend_command", required=True)
    esp = es_sub.add_parser("pending", help="List reservations still at their worst case.")
    esp.set_defaults(func=_cmd_spend_pending)
    esr = es_sub.add_parser(
        "reconcile", help="Release a stale reservation (its process was killed) at its "
        "actual cost, from the provider's usage page.")
    esr.add_argument("reservation", help="The reservation id (see `ares eval spend pending`).")
    esr.add_argument("--cost", type=float, required=True, help="The attempt's actual USD cost.")
    esr.add_argument("--note", default="", help="Why, and where the cost came from.")
    esr.add_argument("--force", action="store_true",
                     help="Reconcile even though the reserving pid is still alive on this host.")
    esr.set_defaults(func=_cmd_spend_reconcile)

    db = sub.add_parser("db", help="Derived experiment store ([store] extra).")
    db_sub = db.add_subparsers(dest="db_command", required=True)
    du = db_sub.add_parser("upgrade", help="Create or migrate the store (alembic upgrade head).")
    du.add_argument("--url", default=None, help="SQLAlchemy URL (default: "
                    "$ARES_STORE_URL, else sqlite:///eval-out/ares.db).")
    du.set_defaults(func=_cmd_db_upgrade)
    di = db_sub.add_parser("import", help="Import run records (idempotent, by run_id).")
    di.add_argument("runs", help="A runs.jsonl written by ares eval blue.")
    di.add_argument("--url", default=None, help="As for db upgrade.")
    di.add_argument("--replace", action="store_true",
                    help="Overwrite stored runs whose record differs from the file.")
    di.set_defaults(func=_cmd_db_import)

    return p


def _store_url(flag: str | None) -> str:
    from ares.store import DEFAULT_URL

    return flag or os.environ.get("ARES_STORE_URL") or DEFAULT_URL


def _cmd_db_upgrade(args: argparse.Namespace) -> int:
    from ares.store import StoreUnavailable
    from ares.store.db import upgrade

    try:
        upgrade(_store_url(args.url))
    except StoreUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"store at head: {_store_url(args.url)}")
    return 0


def _cmd_db_import(args: argparse.Namespace) -> int:
    from ares.store import StoreConflict, StoreUnavailable
    from ares.store.importer import import_runs

    try:
        res = import_runs(args.runs, _store_url(args.url), replace=args.replace)
    except StoreUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except StoreConflict as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    except (OSError, ValueError) as exc:
        print(f"cannot import {args.runs}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"added": res.added, "unchanged": res.unchanged,
                      "replaced": res.replaced, "experiments": res.experiments}))
    return 0


def _cmd_spend_pending(args: argparse.Namespace) -> int:
    from ares.eval.blue import spend

    ledger = _spend_ledger(args.spend_ledger)
    try:
        rows = spend.pending(ledger)
    except spend.LedgerError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    keep = ("reservation", "run_id", "attempt", "cost_usd", "out", "pid", "host")
    print(json.dumps({"ledger": str(ledger), "pending": [{k: r.get(k) for k in keep}
                                                         for r in rows]}, indent=2))
    return 0


def _cmd_spend_reconcile(args: argparse.Namespace) -> int:
    from ares.eval.blue import spend

    ledger = _spend_ledger(args.spend_ledger)
    try:
        charged = spend.reconcile(ledger, args.reservation, cost=args.cost, note=args.note,
                                  force=args.force)
    except spend.LedgerError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"ledger": str(ledger), "reservation": args.reservation,
                      "status": spend.RECONCILED, "cost_usd": charged,
                      "spent_usd": spend.spend_so_far(ledger)}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.env_file:
        try:
            load_env_file(Path(args.env_file))
        except (OSError, ValueError) as exc:
            print(f"--env-file: {exc}", file=sys.stderr)
            return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
