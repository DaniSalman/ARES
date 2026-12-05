"""End-to-end finalize stage: unit-test regression gate + draft-PR publication.

After the review-first driver selects a working repair, two steps that were run
by hand during bring-up are wired here so a live run does them itself:

1. **Regression gate** — run the app's OWN unit tests on the selected commit AND on
   the accepted base, and compare. Blue's fix is only allowed to publish if it adds
   **no new failures/errors** vs. the base (the "never break functionality"
   promise). This is a real executed check, recorded as a journal event; it never
   upgrades the finding's verdict (review-first: the vuln stays review_selected,
   not independently "confirmed").

2. **Draft-PR publication** — reuse the hardened publisher
   (:class:`ares.app.pull_requests.PullRequestPublisher`) through
   :func:`ares.game.publication.publish_review`, which refuses unless explicitly
   authorized and secret-scans the body. Only fires when a demo repo is configured
   (``CLASSMATE_DEMO_REPO``) and ``authorized`` is set, and always opens a DRAFT —
   never a merge.

Both collaborators are injected so the stage is unit-tested offline with fakes;
the real runner drives Maven in a container, the real publisher factory builds the
GitHub publisher.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # noqa: S404 - fixed docker/git argv, never a shell
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from ares.game.publication import publish_review

if TYPE_CHECKING:
    from ares.app.pull_requests import ReviewSelection
    from ares.game.journal import Journal

# (tests_run, failures_plus_errors) for one commit's unit-test run.
TestCounts = tuple[int, int]
# app_repo, commit -> counts. Raises on an unrunnable suite (treated as "skip").
RegressionRunner = Callable[[Path, str], TestCounts]


class _Publisher(Protocol):
    selection: Any
    def publish(self, title: str, body: str = "", *, draft: bool = False) -> Any: ...


PublisherFactory = Callable[[Path, "ReviewSelection"], _Publisher]


@dataclass(frozen=True)
class RegressionResult:
    """The baseline-vs-patched unit-test comparison for a selected repair."""

    base: TestCounts
    head: TestCounts
    new_failures: int
    ok: bool
    note: str


def run_regression(
    app_repo: Path, base_commit: str, head_commit: str, runner: RegressionRunner
) -> RegressionResult:
    """Run the app's unit tests on base and head; pass iff head adds no new failures."""
    base = runner(app_repo, base_commit)
    head = runner(app_repo, head_commit)
    new_failures = max(0, head[1] - base[1])
    ok = head[0] > 0 and new_failures == 0
    note = (
        f"baseline {base[1]} failed/errored of {base[0]}; patched {head[1]} of "
        f"{head[0]}; new vs baseline: {new_failures}"
    )
    return RegressionResult(base=base, head=head, new_failures=new_failures, ok=ok, note=note)


# -- the real Maven-in-a-container runner (default) ------------------------

_TESTS_RUN_RE = re.compile(r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+)")
_DEFAULT_MVN_IMAGE = "maven:3.9-eclipse-temurin-17"


def maven_container_runner(
    app_repo: Path, commit: str, *, subdir: str = "backend",
    image: str | None = None, timeout_s: int = 1800,
) -> TestCounts:
    """Export ``commit`` and run its Maven unit tests in a hardened container.

    Returns the LAST ``Tests run: N, Failures: F, Errors: E`` summary as
    ``(N, F+E)``. Raises ``RegressionError`` if the suite could not be run at all
    (no docker, export failed, or no summary line) so the caller can treat it as a
    skip rather than a false pass.
    """
    docker = shutil.which("docker")
    git = shutil.which("git")
    tar = shutil.which("tar")
    if not (docker and git and tar):
        raise RegressionError("docker/git/tar not available for the regression runner")
    work = Path(tempfile.mkdtemp(prefix="ares_reg_"))
    try:
        archive = subprocess.run(  # noqa: S603
            [git, "-C", str(app_repo), "archive", commit],
            capture_output=True, timeout=120, check=False,
        )
        if archive.returncode != 0:
            raise RegressionError(f"git archive {commit[:12]} failed")
        subprocess.run(  # noqa: S603
            [tar, "-x", "-C", str(work)], input=archive.stdout, timeout=120, check=True,
        )
        mod = work / subdir
        proc = subprocess.run(  # noqa: S603
            [docker, "run", "--rm", "--cap-drop", "ALL", "--security-opt",
             "no-new-privileges", "-v", f"{mod}:/app", "-w", "/app",
             "-v", "ares-m2cache:/root/.m2", image or _DEFAULT_MVN_IMAGE,
             "mvn", "-B", "-q", "test"],
            capture_output=True, text=True, timeout=timeout_s, check=False,
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)
    totals = [(int(a), int(b) + int(c)) for a, b, c in _TESTS_RUN_RE.findall(proc.stdout)]
    if not totals:
        raise RegressionError(f"no test summary for {commit[:12]} (suite did not run)")
    # The last 'Tests run' line is the whole-suite total surefire prints at the end.
    return totals[-1]


class RegressionError(RuntimeError):
    """The unit-test suite could not be executed (a skip, never a silent pass)."""


# -- orchestration ---------------------------------------------------------


def finalize_selected(
    *,
    selected: tuple[Any, ...],
    app_repo: Path,
    base_commit: str,
    github_repo: str,
    github_base: str,
    package_builder: Callable[[str], Any],
    journal: Journal,
    runner: RegressionRunner,
    publisher_factory: PublisherFactory,
    authorized: bool,
) -> None:
    """For each review-selected repair: run the regression gate, then (if it passes,
    a demo repo is configured, and publication is authorized) open a DRAFT PR.

    ``package_builder(head_commit)`` returns a review package exposing ``title``,
    ``render_body()`` and ``selection()`` (the driver's ``prepare_package``). Every
    failure is contained and journaled; finalize never raises into the loop.
    """
    for repair in selected:
        head_commit = getattr(repair, "accepted_commit", None)
        finding_id = getattr(repair, "finding_id", "?")
        if not head_commit:
            continue
        # 1) Regression gate.
        try:
            reg = run_regression(app_repo, base_commit, head_commit, runner)
        except Exception as exc:  # noqa: BLE001 - a skip, recorded honestly
            journal.record_event("regression_check", payload={
                "finding_id": finding_id, "head_commit": head_commit, "ok": False,
                "skipped": True, "note": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        journal.record_event("regression_check", payload={
            "finding_id": finding_id, "head_commit": head_commit,
            "ok": reg.ok, "new_failures": reg.new_failures, "note": reg.note})
        if not reg.ok:
            continue
        # 2) Draft-PR publication (authorized + configured only).
        if not (github_repo and authorized):
            continue
        try:
            package = package_builder(head_commit)
            publisher = publisher_factory(app_repo, package.selection())
            # publish_review builds the body from the package itself and opens a
            # DRAFT; the regression result is already journaled above.
            result = publish_review(package, publisher, authorized=True, draft=True)
            journal.record_event("pr_published", payload={
                "finding_id": finding_id, "head_commit": head_commit,
                "url": getattr(result, "url", None) or str(result),
                "repo": github_repo, "base": github_base, "draft": True})
        except Exception as exc:  # noqa: BLE001 - finalize never raises into the loop
            journal.record_event("pr_publish_failed", payload={
                "finding_id": finding_id, "note": f"{type(exc).__name__}: {exc}"[:300]})


def default_authorized(env: dict[str, str] | None = None) -> bool:
    """Publication is off unless the operator explicitly sets ARES_PUBLISH_AUTHORIZED=1."""
    e = env if env is not None else os.environ
    return e.get("ARES_PUBLISH_AUTHORIZED", "").strip() == "1"
