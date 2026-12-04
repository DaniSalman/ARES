"""The ``ares`` command-line entry point.

Subcommands are stubbed until their iterations land (see docs/ITERATION_PLAN.md).
``scope-check`` is live now so the allowlist can be exercised from day one.
"""

from __future__ import annotations

import argparse
import os
import sys

from ares import __version__
from ares.findings import VulnClass
from ares.scope import ScopeError, ScopeGuard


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
    print(f"ARES console on {url}  (Ctrl-C to stop; the agent loop is a descriptive demo)")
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


def _not_yet(name: str, iteration: str):
    def _run(_args: argparse.Namespace) -> int:
        print(
            f"'{name}' is not implemented yet — it lands in {iteration}.\n"
            f"See docs/ITERATION_PLAN.md and the backlog.",
            file=sys.stderr,
        )
        return 3

    return _run


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ares", description="ARES dual-agent security loop.")
    p.add_argument("--version", action="version", version=f"ares {__version__}")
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

    rb = sub.add_parser("run-blue", help="Run the Blue agent (Iteration 2).")
    rb.set_defaults(func=_not_yet("run-blue", "Iteration 2"))

    rl = sub.add_parser("run-loop", help="Run the full exploit->patch->re-test loop (Iteration 2).")
    rl.set_defaults(func=_not_yet("run-loop", "Iteration 2"))

    ev = sub.add_parser("eval", help="Run the evaluation harness (Iteration 3).")
    ev.set_defaults(func=_not_yet("eval", "Iteration 3"))

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
