"""End-to-end finalize stage: orchestrator-authored PR + autonomous GitHub-CI loop.

Once the review-first driver has SELECTED a working repair (Red discovered it, the
orchestrator reviewed Blue's diff as valid, Red re-attacked, and it was
``review_selected``), this stage makes the loop finish itself with no human and no
check that ARES authored locally:

1. **The orchestrator writes and opens the PR.** Its own LLM decides to publish and
   authors the PR title + body; the publisher (git push + ``gh``) is just the tool
   that opens the DRAFT. A harness footer appends the facts the LLM must not fake
   (exact commits, the review-first caveat).

2. **GitHub Actions CI is the functional gate — not an ARES-local test runner.**
   After the PR opens, this stage polls CI. On a RED check it hands the failing log
   back to the orchestrator's Blue-fix delegate ("your diff broke CI like this — fix
   it, preserve Red's fix"), which pushes a new commit to the PR branch; CI re-runs.
   Bounded rounds, then it stops and leaves the draft for a human.

Every collaborator is INJECTED (``pr_author``, ``publisher_factory``, ``ci_poller``,
``blue_ci_fixer``) so the stage is unit-tested fully offline; the launcher supplies
the real ones. Nothing here upgrades a verdict — the vuln stays ``review_selected``,
never independently "confirmed".
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ares.game.publication import publish_review

if TYPE_CHECKING:
    from ares.app.pull_requests import ReviewSelection
    from ares.game.journal import Journal


class _Publisher(Protocol):
    selection: Any
    def publish(self, title: str, body: str = "", *, draft: bool = False) -> Any: ...


PublisherFactory = Callable[[Path, "ReviewSelection"], _Publisher]


# -- orchestrator-authored publication (the loop's LLM writes the PR) -------


@dataclass(frozen=True)
class PubDecision:
    """The orchestrator's publish decision + the PR it writes itself."""

    publish: bool
    title: str
    body: str
    rationale: str


# ctx -> the orchestrator's publication decision.
PrAuthor = Callable[[dict], PubDecision]

_PUB_SYSTEM = (
    "You are the ARES orchestrator finalizing a REVIEW-SELECTED repair in the "
    "review-first adversarial loop. Red discovered the vulnerability, you reviewed "
    "Blue's diff as valid, Red re-attacked, and it was selected. You now decide "
    "whether to open a DRAFT pull request and you WRITE the PR narrative yourself. "
    "GitHub Actions CI will run the functional tests after the PR opens — you do NOT "
    "run tests. Be strictly honest: this is 'review_selected' — credible per your "
    "review, NOT independently verified; never claim 'confirmed', 'verified', "
    "'tested' or 'merged'. Do not invent secrets, tokens or results; the harness "
    "appends the exact commits and the review-first caveat after your body. Respond "
    "with ONLY a JSON object: {\"publish\": true|false, \"title\": \"<concise PR "
    "title>\", \"body\": \"<markdown PR body you author>\", \"rationale\": \"<why>\"}"
)


def orchestrator_pr_author(model: str, completion: Callable[..., Any]) -> PrAuthor:
    """A PR author backed by the orchestrator's own LLM: it decides publish and writes
    the PR prose. Any failure falls back to a safe default (publish, empty body — the
    deterministic footer still carries the real facts)."""
    def author(ctx: dict) -> PubDecision:
        messages = [
            {"role": "system", "content": _PUB_SYSTEM},
            {"role": "user", "content": json.dumps(ctx)[:6000]},
        ]
        try:
            resp = completion(model=model, messages=messages, max_tokens=1400,
                              temperature=0.2, response_format={"type": "json_object"})
            choices = resp.choices if hasattr(resp, "choices") else resp["choices"]
            first = choices[0]
            msg = first.message if hasattr(first, "message") else first["message"]
            content = msg.content if hasattr(msg, "content") else msg["content"]
            d = json.loads(content)
            return PubDecision(
                publish=bool(d.get("publish", True)),
                title=str(d.get("title") or "ARES review-first repair"),
                body=str(d.get("body") or ""),
                rationale=str(d.get("rationale") or ""))
        except Exception as exc:  # noqa: BLE001 - never break finalize
            return PubDecision(True, "ARES review-first repair", "",
                               f"author call failed: {type(exc).__name__}")
    return author


def _factual_footer(base: str, base_commit: str, head: str, head_commit: str) -> str:
    """Harness-guaranteed facts appended under any orchestrator-written PR body."""
    return "\n".join([
        "\n\n---",
        "> **Review-first selection — NOT independently verified.** Review-accepted "
        "and selected as the working source after a Red re-attack; functional "
        "validation is GitHub Actions CI on this PR, not a local ARES check. A draft "
        "for human review and merge — not an approved, tested or merged result.",
        "",
        f"- Base: `{base}` @ `{base_commit[:12]}`",
        f"- Head: `{head}` @ `{head_commit[:12]}`",
        "\n🤖 Generated with [Claude Code](https://claude.com/claude-code)",
    ])


# -- GitHub-CI feedback loop ------------------------------------------------


@dataclass(frozen=True)
class CiStatus:
    """A CI poll result for a PR: ``state`` in pass|fail|pending|unknown + log tail."""

    state: str
    summary: str = ""
    log: str = ""


# pr_number -> CiStatus. Blocks only as long as one poll takes (never sleeps itself).
CiPoller = Callable[[int], CiStatus]
# {pr, head_commit, finding_id, ci_log} -> new head commit (pushed to the PR branch) or None.
BlueCiFixer = Callable[[dict], "str | None"]


# -- orchestration ---------------------------------------------------------


def finalize_selected(  # noqa: PLR0912, PLR0913 - one linear autonomous flow
    *,
    selected: tuple[Any, ...],
    app_repo: Path,
    base_commit: str,
    github_repo: str,
    github_base: str,
    head_branch: str | None = None,
    package_builder: Callable[[str], Any],
    journal: Journal,
    publisher_factory: PublisherFactory,
    authorized: bool,
    pr_author: PrAuthor | None = None,
    ci_poller: CiPoller | None = None,
    blue_ci_fixer: BlueCiFixer | None = None,
    ci_rounds: int = 3,
    ci_timeout_s: int = 1800,
    poll_interval_s: int = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """The orchestrator writes + opens ONE DRAFT PR for the run, on the cumulative
    accepted tip (the last review-selected repair's commit, which contains every stacked
    fix) and covering all review-selected findings; then CI runs on GitHub; on a CI
    failure the orchestrator re-delegates to Blue to fix it (preserving Red's fix) and CI
    re-runs — bounded by ``ci_rounds``.

    Fully autonomous: no ARES-local test gate, no human. Every failure is contained
    and journaled; finalize never raises into the loop.
    """
    # With no orchestrator author wired, fall back to a template publish (empty body
    # → the factual footer still carries the real commits + review-first caveat).
    author: PrAuthor = pr_author or (
        lambda ctx: PubDecision(True, "ARES review-first repair", "", "no author wired"))
    hb = head_branch or f"{github_base}-ARES"

    # ONE PR per run, on the CUMULATIVE accepted tip. The review-first loop stacks each
    # accepted fix on the last, so the final selected repair's commit already contains
    # them all; publishing per-repair would collide on the shared run branch and leave
    # later fixes off the PR. Open a single PR covering every review-selected finding.
    repairs = [r for r in selected if getattr(r, "accepted_commit", None)]
    if not repairs:
        return
    head_commit = repairs[-1].accepted_commit
    finding_ids = [getattr(r, "finding_id", "?") for r in repairs]
    lead = finding_ids[0]

    # 1) Orchestrator decides to publish and writes the PR (covering all findings).
    decision = author({"finding_ids": finding_ids, "head_commit": head_commit,
                       "base": github_base, "repo": github_repo})
    journal.record_event("pr_decision", payload={
        "finding_id": lead, "findings": finding_ids, "publish": decision.publish,
        "authored": bool(decision.body.strip()), "rationale": decision.rationale[:300]})
    if not (github_repo and authorized and decision.publish):
        return

    # 2) The orchestrator opens the DRAFT PR (publisher = its tool).
    pr_number: int | None = None
    try:
        package = package_builder(head_commit)
        publisher = publisher_factory(app_repo, package.selection())
        authored = bool(decision.body.strip())
        body = (decision.body + _factual_footer(
            github_base, base_commit, hb, head_commit)) if authored else None
        result = publish_review(package, publisher, authorized=True, draft=True,
                                title=decision.title if authored else None, body=body)
        pr_number = getattr(result, "number", None)
        journal.record_event("pr_published", payload={
            "finding_id": lead, "findings": finding_ids, "head_commit": head_commit,
            "url": getattr(result, "url", None) or str(result), "number": pr_number,
            "repo": github_repo, "base": github_base, "draft": True,
            "authored_by": "orchestrator" if authored else "template"})
    except Exception as exc:  # noqa: BLE001 - finalize never raises into the loop
        journal.record_event("pr_publish_failed", payload={
            "finding_id": lead, "findings": finding_ids,
            "note": f"{type(exc).__name__}: {exc}"[:300]})
        return

    # 3) Autonomous GitHub-CI loop: poll CI; on failure the orchestrator
    #    re-delegates to Blue (preserving Red's fix); CI re-runs. Bounded.
    if ci_poller is None or pr_number is None:
        return
    cur_head = head_commit
    for rnd in range(1, ci_rounds + 1):
        status = _await_ci(ci_poller, pr_number, ci_timeout_s, poll_interval_s, sleep)
        journal.record_event("ci_result", payload={
            "finding_id": lead, "pr": pr_number, "round": rnd,
            "state": status.state, "summary": status.summary[:300]})
        if status.state == "pass":
            break
        if status.state != "fail" or blue_ci_fixer is None:
            break  # pending/unknown past timeout, or no fixer wired
        new_head = blue_ci_fixer({"pr": pr_number, "head_commit": cur_head,
                                  "finding_id": lead, "ci_log": status.log})
        journal.record_event("ci_blue_fix", payload={
            "finding_id": lead, "pr": pr_number, "round": rnd,
            "fixed": bool(new_head), "new_head": new_head})
        if not new_head:
            break
        cur_head = new_head


def _await_ci(poller: CiPoller, pr: int, timeout_s: int, interval_s: int,
             sleep: Callable[[float], None]) -> CiStatus:
    """Poll CI until it passes/fails or the timeout elapses (then return last status)."""
    waited = 0
    last = CiStatus("unknown")
    while waited <= timeout_s:
        last = poller(pr)
        if last.state in ("pass", "fail"):
            return last
        sleep(interval_s)
        waited += interval_s
    return last


def default_authorized(env: dict[str, str] | None = None) -> bool:
    """Publication is off unless the operator explicitly sets ARES_PUBLISH_AUTHORIZED=1."""
    e = env if env is not None else os.environ
    return e.get("ARES_PUBLISH_AUTHORIZED", "").strip() == "1"
