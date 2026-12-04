"""The ``ares`` command-line entry point.

Subcommands are stubbed until their iterations land (see docs/ITERATION_PLAN.md).
``scope-check`` is live now so the allowlist can be exercised from day one.
"""

from __future__ import annotations

import argparse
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

    pr = sub.add_parser("open-pr", help="Plan or publish a PR for an operator-reviewed fix set.")
    pr.add_argument("--base", required=True, help="Existing base branch on origin.")
    pr.add_argument("--base-commit", required=True, help="Exact base commit used during review.")
    pr.add_argument("--head", help="GitHub branch for the reviewed fixes (default BASE-ARES).")
    pr.add_argument("--head-commit", required=True, help="Exact tested commit to publish.")
    pr.add_argument("--publish", action="store_true", help="Push the head and open the PR.")
    pr.add_argument("--title", help="Pull request title (required with --publish).")
    pr.add_argument("--body-file", type=Path, help="Optional Markdown pull request description.")
    pr.set_defaults(func=_cmd_open_pr)

    rr = sub.add_parser("run-red", help="Run the Red agent (Iteration 1).")
    rr.set_defaults(func=_not_yet("run-red", "Iteration 1"))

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
