"""Offline tests for the end-to-end finalize stage (regression gate + draft PR).

No docker, no git, no GitHub: the regression runner and publisher are injected.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ares.app.pull_requests import ReviewSelection
from ares.live import finalize


class _Journal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def record_event(self, action: str, *, payload: dict | None = None, refs=()) -> None:
        self.events.append((action, payload or {}))


@dataclass
class _Repair:
    finding_id: str
    accepted_commit: str
    candidate_id: str = "cand-x"


class _Package:
    """Minimal object satisfying publish_review's checks."""

    title = "ARES repair"
    secret_scan_ok = True
    base_commit = "a" * 40
    head_commit = "b" * 40

    def selection(self) -> ReviewSelection:
        return ReviewSelection(base="main", base_commit="a" * 40,
                               head="main-ARES", head_commit="b" * 40)

    def render_body(self) -> str:
        return "body"


class _Publisher:
    def __init__(self, root: Path, selection: ReviewSelection) -> None:
        self.selection = selection
        self.published: list[tuple[str, bool]] = []

    def publish(self, title: str, body: str = "", *, draft: bool = False):
        self.published.append((title, draft))
        return type("R", (), {"url": "https://example.test/pr/1"})()


def _counts_runner(mapping: dict[str, finalize.TestCounts]) -> finalize.RegressionRunner:
    return lambda _repo, commit: mapping[commit]


def test_run_regression_pass_and_fail() -> None:
    runner = _counts_runner({"base": (80, 3), "good": (80, 3), "bad": (80, 5)})
    ok = finalize.run_regression(Path("."), "base", "good", runner)
    assert ok.ok and ok.new_failures == 0
    bad = finalize.run_regression(Path("."), "base", "bad", runner)
    assert not bad.ok and bad.new_failures == 2


def test_finalize_publishes_draft_when_authorized() -> None:
    j = _Journal()
    captured: list[_Publisher] = []

    def factory(root, selection):
        p = _Publisher(root, selection)
        captured.append(p)
        return p

    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, runner=_counts_runner({"a" * 40: (80, 3), "b" * 40: (80, 3)}),
        publisher_factory=factory, authorized=True,
    )
    actions = [a for a, _ in j.events]
    assert "regression_check" in actions and "pr_published" in actions
    assert captured and captured[0].published == [("ARES repair", True)]  # DRAFT


def test_finalize_does_not_publish_when_unauthorized() -> None:
    j = _Journal()
    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, runner=_counts_runner({"a" * 40: (80, 3), "b" * 40: (80, 3)}),
        publisher_factory=_Publisher, authorized=False,
    )
    actions = [a for a, _ in j.events]
    assert "regression_check" in actions and "pr_published" not in actions


def test_finalize_blocks_publish_when_regression_regresses() -> None:
    j = _Journal()
    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, runner=_counts_runner({"a" * 40: (80, 3), "b" * 40: (80, 6)}),
        publisher_factory=_Publisher, authorized=True,
    )
    actions = [a for a, _ in j.events]
    assert "regression_check" in actions and "pr_published" not in actions
    reg = next(p for a, p in j.events if a == "regression_check")
    assert reg["ok"] is False and reg["new_failures"] == 3


def test_finalize_records_skip_when_runner_raises() -> None:
    j = _Journal()

    def boom(_repo, _commit):
        raise finalize.RegressionError("no docker")

    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, runner=boom, publisher_factory=_Publisher, authorized=True,
    )
    reg = next(p for a, p in j.events if a == "regression_check")
    assert reg.get("skipped") is True and reg["ok"] is False


def test_default_authorized_gate() -> None:
    assert finalize.default_authorized({"ARES_PUBLISH_AUTHORIZED": "1"}) is True
    assert finalize.default_authorized({}) is False
