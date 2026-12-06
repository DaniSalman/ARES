"""Turn a finished game into one draft pull request. Plain code; no model.

    python -m ares.game_v0.publish --repo PATH --log runs/game/<id>/game.json            # plan only
    python -m ares.game_v0.publish --repo PATH --log runs/game/<id>/game.json --publish  # open it

Publishing is OFF by default: without ``--publish`` this only checks that the
game can be published and prints the title and body it would use.

The push and the pull request are done by the existing, hardened
:class:`ares.app.pull_requests.PullRequestPublisher`; this module only decides
WHAT to publish (the game branch into the branch the game started from) and
writes the body from ``game.json``. The pull request is then marked as a draft
and is never merged from here: a human reviews and merges.
"""

from __future__ import annotations

import argparse
import subprocess  # noqa: S404 - fixed git/gh invocations, never a shell
import sys
from collections.abc import Callable
from pathlib import Path

from ares.app.pull_requests import PullRequestError, PullRequestPublisher, ReviewSelection
from ares.game_v0.models import GameLog, Status

_CLOSED = (Status.FIXED, Status.FIXED_INCIDENTALLY)
_WORDS = {
    Status.FIXED: "fixed",
    Status.FIXED_INCIDENTALLY: "fixed by another fix",
    Status.UNRESOLVED: "NOT fixed",
    Status.REJECTED: "rejected (the reported attack did not work)",
    Status.NEEDS_VALIDATION: "could not be checked",
    Status.OPEN: "open",
}


PublisherFactory = Callable[[Path, ReviewSelection], PullRequestPublisher]


class NothingToPublish(RuntimeError):
    """The game kept no fix, so there is no change to propose."""


def pr_title(log: GameLog) -> str:
    fixed = sum(1 for f in log.findings if f.status in _CLOSED)
    plural = "fix" if fixed == 1 else "fixes"
    return f"ARES game {log.run_id}: {fixed} verified security {plural} for {log.base_branch}"


def _yes_no(value: bool | None) -> str:
    return "not run" if value is None else ("pass" if value else "FAIL")


def pr_body(log: GameLog, agents: str = "not recorded") -> str:
    """The pull request body, generated from the game log. Never contains an exploit."""
    fix_turns = [t for t in log.turns if t.kind == "fix"]
    lines = [
        "## What this is",
        "",
        f"The result of ARES game `{log.run_id}`, played on `{log.base_branch}` at "
        f"`{log.base_commit[:10]}`. Each commit on this branch is one fix that the game's "
        "verifier accepted by running it: the application still starts, its own tests still "
        "pass, and the attack no longer works. The last commit adds the attacks as regression "
        "tests under `tests/security/`.",
        "",
        f"**Outcome: `{log.outcome.value if log.outcome else 'unknown'}`** "
        f"after {log.rounds} round(s). Agents: {agents}.",
        "",
        "## Findings",
        "",
        "| Finding | Class | Where | Result | Attempts | Commit |",
        "|---|---|---|---|---|---|",
    ]
    for f in log.findings:
        commit = f"`{f.fixed_by[:10]}`" if f.fixed_by else ""
        origin = f" ({f.origin})" if f.origin else ""
        lines.append(f"| {f.title}{origin} | {f.vuln_class} | {f.component or ''} "
                     f"| {_WORDS[f.status]} | {f.attempts} | {commit} |")
    lines += [
        "",
        "## Checks",
        "",
        f"- The application's own tests before the game: **{_yes_no(log.baseline_tests_passed)}**",
        f"- The application's own tests after the game: **{_yes_no(log.final_tests_passed)}**",
        f"- Changes Blue submitted: {len(fix_turns)}; kept: "
        f"{sum(1 for t in fix_turns if t.verdict == 'fixed')}; discarded: "
        f"{sum(1 for t in fix_turns if t.verdict != 'fixed')}",
    ]
    unresolved = [f for f in log.findings if f.status is Status.UNRESOLVED]
    if unresolved:
        lines += ["", "## Still open", "",
                  "These were confirmed and are NOT fixed by this pull request. Details are "
                  "kept out of this page on purpose."]
        lines += [f"- {f.title} ({f.vuln_class}, {f.component or 'component unknown'}); "
                  f"last result: {f.last_verdict.value if f.last_verdict else 'none'}"
                  for f in unresolved]
    lines += [
        "",
        "## Before merging",
        "",
        "- Read each commit: the fixes were written by an agent and checked by execution, "
        "not by a person.",
        "- A passing game means these attacks stopped working. It does not mean the "
        "application has no other vulnerability.",
        "",
        "Opened by the ARES game's publish step (plain code, no model). Draft: a human "
        "reviews and merges.",
    ]
    return "\n".join(lines) + "\n"


def selection_for(repo: Path, log: GameLog) -> ReviewSelection:
    """The exact branches and commits to publish: the game branch into its starting branch."""
    if not any(f.status in _CLOSED for f in log.findings):
        raise NothingToPublish(f"game {log.run_id} kept no fix; there is nothing to publish")
    head = subprocess.run(  # noqa: S603
        ["git", "rev-parse", f"refs/heads/{log.game_branch}"],  # noqa: S607
        cwd=repo, capture_output=True, text=True, check=False,
    )
    if head.returncode != 0:
        raise NothingToPublish(f"the game branch {log.game_branch} is not in {repo}")
    return ReviewSelection(log.base_branch, log.base_commit, log.game_branch, head.stdout.strip())


def _mark_draft(repo: Path, url: str) -> None:
    done = subprocess.run(  # noqa: S603
        ["gh", "pr", "ready", "--undo", url],  # noqa: S607
        cwd=repo, capture_output=True, text=True, check=False,
    )
    if done.returncode != 0:
        raise PullRequestError(f"opened {url} but could not mark it as a draft: "
                               f"{done.stderr.strip()[:300]}")


def publish(
    repo: Path,
    log: GameLog,
    *,
    confirm: bool = False,
    agents: str = "not recorded",
    publisher_factory: PublisherFactory = PullRequestPublisher,
    mark_draft: Callable[[Path, str], None] = _mark_draft,
) -> dict:
    """Plan (default) or open the draft pull request for a finished game.

    ``confirm=False`` writes nothing anywhere: it runs the publisher's read-only
    checks and returns what would be published.
    """
    selection = selection_for(repo, log)
    publisher = publisher_factory(repo, selection)
    plan = {"base": selection.base, "head": selection.head, "head_commit": selection.head_commit,
            "title": pr_title(log), "body": pr_body(log, agents), "url": None, "published": False}
    if not confirm:
        publisher.prepare()  # read-only: clean worktree, base unmoved on origin, GitHub origin
        return plan
    result = publisher.publish(plan["title"], plan["body"])
    mark_draft(repo, result.url)
    return {**plan, "url": result.url, "published": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ares.game_v0.publish")
    parser.add_argument("--repo", type=Path, required=True, help="the target git repository")
    parser.add_argument("--log", type=Path, required=True, help="the game's game.json")
    parser.add_argument("--agents", default="not recorded", help="who played, for the body")
    parser.add_argument("--publish", action="store_true",
                        help="push the game branch and open the draft pull request")
    args = parser.parse_args(argv)
    log = GameLog.model_validate_json(args.log.read_text())
    try:
        result = publish(args.repo.resolve(), log, confirm=args.publish, agents=args.agents)
    except (NothingToPublish, PullRequestError) as error:
        print(f"Not published: {error}")
        return 1
    print(f"{result['head']} -> {result['base']}\n{result['title']}\n\n{result['body']}")
    print(f"Draft pull request: {result['url']}" if result["published"]
          else "Plan only. Nothing was pushed. Add --publish to open the draft pull request.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
