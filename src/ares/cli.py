"""The ``ares`` command-line entry point.

``scope-check`` and ``run-red`` are live; the rest are stubbed until their
iterations land (see docs/ITERATION_PLAN.md).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ares import __version__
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


def _build_client():
    """Build the model client for a real run. Monkeypatched in tests to a fake."""
    from ares.red.model import ModelClient

    return ModelClient()


def _cmd_run_red(args: argparse.Namespace) -> int:
    from ares.findings import VulnClass
    from ares.red.engine import Objective
    from ares.red.targets import start_lab001

    if args.engine == "sdk":
        from ares.red.sdk_engine import SdkReActEngine as Engine
    else:
        from ares.red.engine import CustomReActEngine as Engine

    if args.target != "lab001":
        print(
            f"unknown target '{args.target}' (only 'lab001' is wired in this skeleton)",
            file=sys.stderr,
        )
        return 2

    lab = start_lab001()
    try:
        engine = Engine(_build_client(), identities=lab.identities, trace_path=args.trace)
        creds = "; ".join(f"{i.label} -> '{i.header_value}'" for i in lab.identities)
        briefing = (
            "The app exposes GET /api/documents/<id> (integer ids). You hold valid "
            f"credentials for cross-user (IDOR) testing: {creds}. Send the token in the "
            "Authorization header. Prove one identity can read another's document."
        )
        objective = Objective(
            vuln_classes=(VulnClass.IDOR,), max_steps=args.max_steps, briefing=briefing
        )
        trace = engine.run(lab.target, objective)
    finally:
        lab.stop()

    out = Path(args.out)
    payload = [json.loads(f.model_dump_json()) for f in trace.findings]
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    confirmed = [f for f in trace.findings if f.verdict.value == "confirmed"]
    print(
        f"run-red: {len(trace.steps)} steps, {len(trace.findings)} finding(s), "
        f"{len(confirmed)} confirmed"
    )
    print(f"findings -> {out}")
    print(f"trace    -> {args.trace}")
    return 0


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

    rr = sub.add_parser("run-red", help="Run the Red agent walking skeleton against a lab target.")
    rr.add_argument(
        "--target", default="lab001", help="Target id ('lab001' only in this skeleton)."
    )
    rr.add_argument("--trace", default="trace.jsonl", help="Where to write the JSONL trajectory.")
    rr.add_argument("--out", default="findings.json", help="Where to write the findings JSON.")
    rr.add_argument(
        "--max-steps", type=int, default=25, help="Step budget (provisional default, ADR-0001)."
    )
    rr.add_argument(
        "--engine",
        choices=["react", "sdk"],
        default="react",
        help="Red loop engine: hand-rolled 'react' (default) or SDK-based 'sdk' (ADR-0014).",
    )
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
