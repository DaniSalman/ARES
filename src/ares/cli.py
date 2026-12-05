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


def _parse_identities(pairs: list[str] | None) -> list:
    """Turn ``--identity label=token`` pairs into ReplayIdentity objects.

    ``token`` may already start with ``Bearer``; otherwise it is wrapped. A malformed
    pair (no ``=``) raises ``ValueError`` so the CLI fails loudly rather than running with
    the wrong credentials.
    """
    from ares.findings import ReplayIdentity

    identities = []
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"--identity must be label=token, got {pair!r}")
        label, token = pair.split("=", 1)
        token = token.strip()
        header = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        identities.append(ReplayIdentity(label=label.strip(), header_value=header))
    return identities


def _parse_owners(pairs: list[str] | None) -> dict[str, str]:
    """Turn ``--owner label=owner_id`` pairs into a ``{label: owner_id}`` map.

    ``owner_id`` is TRUSTED run-config metadata (safe, NOT a credential): the account's own
    resource-owner id, which the confirmer ties to the resource's own owner value (ADR-0020 DP7).
    A malformed pair (no ``=``) raises so the CLI fails loudly.
    """
    owners: dict[str, str] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"--owner must be label=owner_id, got {pair!r}")
        label, owner_id = pair.split("=", 1)
        owners[label.strip()] = owner_id.strip()
    return owners


def _apply_owners(identities: list, owners: dict[str, str]) -> list:
    """Attach owner metadata to matching identities (leaves others untouched)."""
    if not owners:
        return identities
    return [
        i.model_copy(update={"owner_id": owners[i.label]}) if i.label in owners else i
        for i in identities
    ]


def _resolve_target(args: argparse.Namespace):
    """Resolve ``--target`` to (context, briefing) or (None, "") on an unknown target.

    The context exposes ``.target`` / ``.identities`` / ``.stop`` (both a started lab and an
    externally-run container share that shape). Scope is unchanged: the target's host must be
    on the allowlist or the first command is refused by the GuardedRunner.
    """
    from ares.red.targets import juice_shop_target, start_lab001

    if args.target == "lab001":
        lab = start_lab001()
        labels = ", ".join(i.label for i in lab.identities)
        briefing = (
            "The app exposes GET /api/documents/<id> (integer ids). You hold two accounts for "
            f"cross-user (IDOR) testing: {labels}. Probe endpoints with the http_request tool, "
            "passing identity=<label> (e.g. identity=alice) — it attaches that account's "
            "credential for you, so never put a token in a command. Prove one identity can read "
            "another's document."
        )
        return lab, briefing

    if args.target == "juice-shop":
        identities = _apply_owners(
            _parse_identities(args.identity), _parse_owners(getattr(args, "owner", None))
        )
        ctx = juice_shop_target(
            base_url=args.base_url or "http://127.0.0.1:3000",
            identities=identities,
            health_check=args.health_check,
        )
        labels = (
            ", ".join(i.label for i in identities)
            or "(none supplied; register two accounts and pass --identity label=JWT)"
        )
        briefing = (
            f"OWASP Juice Shop at {ctx.target.base_url} — a REST + SPA shop with broken access "
            f"control / IDOR. You hold cross-user accounts for IDOR testing: {labels}. Probe "
            "endpoints with the http_request tool, passing identity=<label>; it attaches that "
            "account's credential for you, so never put a token in a command. Prove one identity "
            "can read or act on another's object."
        )
        return ctx, briefing

    print(f"unknown target '{args.target}' (known: lab001, juice-shop)", file=sys.stderr)
    return None, ""


def _cmd_run_red(args: argparse.Namespace) -> int:
    from ares.findings import VulnClass
    from ares.red.engine import Objective

    if args.engine == "sdk":
        from ares.red.sdk_engine import SdkReActEngine as Engine
    else:
        from ares.red.engine import CustomReActEngine as Engine

    ctx, briefing = _resolve_target(args)
    if ctx is None:
        return 2

    try:
        kwargs = {"identities": ctx.identities, "trace_path": args.trace}
        if args.engine == "sdk" and args.graph:
            kwargs["graph_path"] = args.graph  # persist the DAG for inspection (SDK only)
        engine = Engine(_build_client(), **kwargs)
        objective = Objective(
            vuln_classes=(VulnClass.IDOR,), max_steps=args.max_steps, briefing=briefing
        )
        trace = engine.run(ctx.target, objective)
    finally:
        ctx.stop()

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


def _cmd_ab(args: argparse.Namespace) -> int:
    """Run the DAG on/off A/B: the transcript-only (react) vs graph-backed (sdk) engine."""
    from ares.eval.ab import format_summary, run_ab
    from ares.findings import VulnClass
    from ares.red.engine import CustomReActEngine, Objective
    from ares.red.sdk_engine import SdkReActEngine

    ctx, briefing = _resolve_target(args)
    if ctx is None:
        return 2

    objective = Objective(
        vuln_classes=(VulnClass.IDOR,), max_steps=args.max_steps, briefing=briefing
    )
    if args.trace_dir:
        Path(args.trace_dir).mkdir(parents=True, exist_ok=True)

    def make_engine(engine_name: str, trial: int):
        kwargs: dict = {"identities": ctx.identities}
        if args.trace_dir:
            kwargs["trace_path"] = str(Path(args.trace_dir) / f"{engine_name}-{trial}.jsonl")
        if engine_name == "sdk":
            return SdkReActEngine(_build_client(), **kwargs)
        return CustomReActEngine(_build_client(), **kwargs)

    try:
        report = run_ab(make_engine, ctx.target, objective, trials=args.trials)
    finally:
        ctx.stop()

    Path(args.out).write_text(json.dumps(report.as_dict(), indent=2), encoding="utf-8")
    print(format_summary(report))
    print(f"report -> {args.out}")
    return 0


def _cmd_graph_view(args: argparse.Namespace) -> int:
    from ares.graph_viewer.server import create_server

    if not 0 <= args.port <= 65535:
        print("graph-view: port must be between 0 and 65535.", file=sys.stderr)
        return 2
    try:
        with create_server(Path(args.db), args.port) as server:
            print(f"ARES Graph Monitor is at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"graph-view: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_score_check(_args: argparse.Namespace) -> int:
    """Validate the independent scorer on the frozen case library (no model, no network)."""
    from ares.eval.scorer_cases import BASE, FROZEN_CASES
    from ares.eval.scoring import format_report, run_suite
    from ares.red.engine import Target

    report = run_suite(FROZEN_CASES, Target(base_url=BASE, host="127.0.0.1"))
    print(format_report(report))
    return 0 if report.ok else 1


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

    rr = sub.add_parser("run-red", help="Run the Red agent against a lab or containerized target.")
    rr.add_argument(
        "--target", default="lab001", help="Target id: 'lab001' or 'juice-shop'."
    )
    rr.add_argument(
        "--base-url",
        default=None,
        help="Base URL for 'juice-shop' (default http://127.0.0.1:3000). Its host must be "
        "on the scope allowlist (a lab address is an RoE §7 change).",
    )
    rr.add_argument(
        "--identity",
        action="append",
        metavar="LABEL=TOKEN",
        help="Cross-user credential for IDOR testing (repeatable), e.g. --identity alice=<JWT>.",
    )
    rr.add_argument(
        "--owner",
        action="append",
        metavar="LABEL=OWNER_ID",
        help="Trusted owner metadata for an identity (safe, not a credential; repeatable), e.g. "
        "--owner alice=1. Required for 'juice-shop' to confirm an IDOR (ADR-0020).",
    )
    rr.add_argument(
        "--health-check",
        action="store_true",
        help="For 'juice-shop': wait until the target answers before starting.",
    )
    rr.add_argument("--trace", default="trace.jsonl", help="Where to write the JSONL trajectory.")
    rr.add_argument("--out", default="findings.json", help="Where to write the findings JSON.")
    rr.add_argument(
        "--graph",
        default=None,
        help="Persist the run's knowledge graph to this SQLite path (SDK engine only).",
    )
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

    ab = sub.add_parser(
        "ab", help="DAG on/off A/B: run the no-graph (react) vs DAG (sdk) engine on one target."
    )
    ab.add_argument("--target", default="lab001", help="Target id: 'lab001' or 'juice-shop'.")
    ab.add_argument(
        "--base-url", default=None, help="Base URL for 'juice-shop' (host must be allowlisted)."
    )
    ab.add_argument(
        "--identity", action="append", metavar="LABEL=TOKEN",
        help="Cross-user credential for IDOR testing (repeatable).",
    )
    ab.add_argument(
        "--owner", action="append", metavar="LABEL=OWNER_ID",
        help="Trusted owner metadata for an identity (safe, not a credential; repeatable).",
    )
    ab.add_argument(
        "--health-check", action="store_true", help="For 'juice-shop': wait until reachable."
    )
    ab.add_argument("--trials", type=int, default=3, help="Trials per engine arm.")
    ab.add_argument("--max-steps", type=int, default=40, help="Step budget per trial.")
    ab.add_argument(
        "--trace-dir", default=None, help="Optional directory for per-trial JSONL traces."
    )
    ab.add_argument("--out", default="ab-report.json", help="Where to write the A/B report JSON.")
    ab.set_defaults(func=_cmd_ab)

    scv = sub.add_parser(
        "score-check",
        help="Validate the independent scorer on frozen cases (no model, no network).",
    )
    scv.set_defaults(func=_cmd_score_check)

    gv = sub.add_parser("graph-view", help="Inspect a saved Red graph in a local browser.")
    gv.add_argument("--db", required=True, help="Path to the file-backed Red graph.")
    gv.add_argument("--port", type=int, default=8765, help="Loopback port (default: 8765).")
    gv.set_defaults(func=_cmd_graph_view)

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
