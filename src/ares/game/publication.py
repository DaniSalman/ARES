"""The controller-owned review package and explicit, draft-first publication (R08, §15.2).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

Publication reuses Ibrahim's :class:`~ares.app.pull_requests.PullRequestPublisher`
and all of its protections (clean worktree, base/head SHA and ancestry checks,
occupied-branch and duplicate/retry handling, mergeability read, no merge). This
module adds the piece §15.2 asks for on top: a **controller-owned immutable
package** that ties the requested head to the exact reviewed cumulative artifact
and base, names the tested identities and evidence, and — because this is the
review-first profile — **states plainly what was not verified and what was never
executed**. It never presents a review selection as a verified or merged fix.

Two guard rails the module enforces before anything leaves the machine:

* **explicit authorization** — :func:`publish_review` refuses unless the operator/
  run workflow passes ``authorized=True``; a prepared package is not a decision
  to publish (§15.2);
* **secret filtering** — the rendered body is scanned for obvious secrets; a hit
  blocks publication rather than pushing credentials to a PR.

A mergeable PR is still not an approved, tested or merged PR: human review,
required CI and a human merge remain. If the base or code changes, the
publisher's own ancestry/clean-worktree checks reject the stale head; the package
must be rebuilt against the new selection.
"""

from __future__ import annotations

import re
from typing import Protocol

from pydantic import Field

from ares.app.pull_requests import ReviewSelection
from ares.game.campaign import CampaignSummary
from ares.game.contracts import EvidenceRef, Label, Text, _Record

_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")

# Obvious secret shapes; a hit blocks publication. Names, not the matched bytes,
# are surfaced so the scan result itself never leaks a credential.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key_id", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |)PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    ("assigned_secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password|passwd)\b\s*[:=]\s*"
        r"['\"]?[A-Za-z0-9/_+\-]{16,}"
    )),
)


class PublicationError(RuntimeError):
    """Publication cannot safely proceed (unauthorized, secret found, or bad state)."""


def scan_for_secrets(text: str) -> list[str]:
    """Return the NAMES of any secret shapes found in ``text`` (never the values)."""
    return [name for name, pattern in _SECRET_PATTERNS if pattern.search(text)]


class ReviewPackage(_Record):
    """An immutable publication package tying a head to the reviewed artifact (§15.2)."""

    title: Text
    base: Label
    base_commit: Label
    head: Label
    head_commit: Label  # the review-selected cumulative accepted source
    issue_ref: Label | None = None  # e.g. "#123" the PR closes
    openspec_change: Label | None = None
    decision_refs: tuple[Label, ...] = Field(default=(), max_length=100)
    deployment_ids: tuple[Label, ...] = Field(default=(), max_length=100)
    evaluator_revision: Label | None = None
    validation_policy: Label | None = None
    original_evidence: tuple[EvidenceRef, ...] = ()
    regression_evidence: tuple[EvidenceRef, ...] = ()
    summary: CampaignSummary
    # Review-first is NEVER an independently verified result; this is always True
    # here, and the rendered body says so explicitly.
    unverified: bool = True
    secret_scan_ok: bool = True

    def selection(self) -> ReviewSelection:
        """The exact base/head commits the publisher must act on."""
        return ReviewSelection(
            base=self.base, base_commit=self.base_commit,
            head=self.head, head_commit=self.head_commit,
        )

    def render_body(self) -> str:
        """A PR body that states the selection, the evidence, and — plainly — the limits."""
        s = self.summary
        lines: list[str] = []
        if self.unverified:
            lines.append(
                "> **Review-first selection — NOT independently verified.** The changes below "
                "were review-accepted and selected as the working source after an ARTEX "
                "challenge; no independent executed confirmation established a verified repair. "
                "This is a draft for human review, required CI and a human merge — not an "
                "approved, tested or merged result."
            )
            lines.append("")
        lines.append(f"## Reviewed selection\n- Base: `{self.base}` @ `{self.base_commit}`")
        lines.append(f"- Head: `{self.head}` @ `{self.head_commit}` (cumulative accepted source)")
        if self.issue_ref:
            lines.append(f"- Closes {self.issue_ref}")
        if self.openspec_change:
            lines.append(f"- OpenSpec change: `{self.openspec_change}`")
        if self.decision_refs:
            lines.append(f"- Decisions: {', '.join(self.decision_refs)}")
        if self.deployment_ids:
            lines.append(f"- Tested candidate deployments: {', '.join(self.deployment_ids)}")
        if self.evaluator_revision:
            lines.append(f"- Evaluator/validation revision: `{self.evaluator_revision}`")
        if self.validation_policy:
            lines.append(f"- Validation policy: {self.validation_policy}")

        lines.append("\n## Review-selected changes (review_accepted; not verified)")
        if s.review_selected:
            for rep in s.review_selected:
                dep = f" → {rep.deployment_id}" if rep.deployment_id else ""
                lines.append(
                    f"- `{rep.candidate_id}` (finding `{rep.finding_id}`) @ "
                    f"`{rep.accepted_commit}`{dep}"
                )
        else:
            lines.append("- none")

        verified = (
            ", ".join(s.verified_repairs) if s.verified_repairs
            else "none (review-first profile establishes no verified repair)"
        )
        lines.append(f"\n## Independently verified durable fixes\n- {verified}")

        for heading, items in (
            ("Residual / still-open findings", s.residual_findings),
            ("Rejected candidates", s.rejected_candidates),
            ("Held items", s.held_items),
            ("Introduced / reopened (attribution)", s.introduced_or_reopened),
            ("Checks NOT executed or failed", s.unexecuted_or_failed_checks),
        ):
            lines.append(f"\n## {heading}")
            if items:
                lines.extend(f"- {item}" for item in items)
            else:
                lines.append("- none")

        lines.append("\n## Evidence")
        orig = ", ".join(r.record_id for r in self.original_evidence) or "none recorded"
        regr = ", ".join(r.record_id for r in self.regression_evidence) or "none recorded"
        lines.append(f"- Original finding evidence: {orig}")
        lines.append(f"- Regression evidence: {regr}")

        lines.append("\n## Cost and completion")
        if s.spend:
            for resource, amount in sorted(s.spend.items()):
                lines.append(f"- {resource}: {amount}")
        else:
            lines.append("- spend: not recorded")
        lines.append(f"- Rounds run: {s.rounds_run}")
        lines.append(f"- Stop reason: {s.stop_reason.value if s.stop_reason else 'in progress'}")
        lines.append(f"- {s.completion_note}")
        return "\n".join(lines)


class PublisherLike(Protocol):
    """The slice of :class:`~ares.app.pull_requests.PullRequestPublisher` used here."""

    selection: ReviewSelection

    def publish(self, title: str, body: str = "", *, draft: bool = False) -> object: ...


def build_review_package(
    *,
    title: str,
    base: str,
    base_commit: str,
    head: str,
    head_commit: str,
    summary: CampaignSummary,
    issue_ref: str | None = None,
    openspec_change: str | None = None,
    decision_refs: tuple[str, ...] = (),
    deployment_ids: tuple[str, ...] = (),
    evaluator_revision: str | None = None,
    validation_policy: str | None = None,
    original_evidence: tuple[EvidenceRef, ...] = (),
    regression_evidence: tuple[EvidenceRef, ...] = (),
) -> ReviewPackage:
    """Assemble the immutable package and run the secret scan over its rendered body."""
    package = ReviewPackage(
        title=title[:4096],
        base=base, base_commit=base_commit, head=head, head_commit=head_commit,
        issue_ref=issue_ref, openspec_change=openspec_change,
        decision_refs=tuple(decision_refs), deployment_ids=tuple(deployment_ids),
        evaluator_revision=evaluator_revision, validation_policy=validation_policy,
        original_evidence=original_evidence, regression_evidence=regression_evidence,
        summary=summary, unverified=True, secret_scan_ok=True,
    )
    found = scan_for_secrets(package.render_body())
    return package.model_copy(update={"secret_scan_ok": not found})


def publish_review(
    package: ReviewPackage,
    publisher: PublisherLike,
    *,
    authorized: bool,
    draft: bool = True,
    title: str | None = None,
    body: str | None = None,
) -> object:
    """Publish the package as a DRAFT PR, only on explicit authorization (§15.2).

    Refuses when the operator/run workflow has not authorized it, when the secret
    scan found something, or when the publisher's selection does not match the
    package (so a package can never be published against a different head/base).
    Never merges — it opens/resumes a draft PR for human review and CI.
    """
    if not authorized:
        raise PublicationError(
            "publication must be explicitly authorized by the operator/run workflow"
        )
    # The published title/body may be ORCHESTRATOR-authored (the loop's LLM writes
    # the PR narrative); fall back to the deterministic package otherwise. Either
    # way the body is secret-scanned, the commits/selection are validated, and the
    # caller is expected to have appended the factual, review-first footer.
    pub_title = title if title is not None else package.title
    if body is not None:
        if scan_for_secrets(body):
            raise PublicationError(
                "refusing to publish: the PR body matched a secret pattern — redact and rebuild"
            )
        pub_body = body
    else:
        if not package.secret_scan_ok:
            raise PublicationError(
                "refusing to publish: the review body matched a secret pattern — redact and rebuild"
            )
        pub_body = package.render_body()
    for name, commit in (("base", package.base_commit), ("head", package.head_commit)):
        if not _FULL_SHA.match(commit):
            raise PublicationError(f"{name} commit must be a full 40-char lowercase sha: {commit}")
    if publisher.selection != package.selection():
        raise PublicationError(
            "publisher is bound to a different selection than the reviewed package"
        )
    return publisher.publish(pub_title, pub_body, draft=draft)
