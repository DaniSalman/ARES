"""Offline tests for the autonomous finalize stage.

No docker, no git, no GitHub: the orchestrator PR author, publisher, CI poller and
Blue-CI fixer are all injected. The loop writes + opens a DRAFT PR, then drives a
bounded GitHub-CI feedback loop that re-delegates to Blue on a red check.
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
        self.published: list[tuple[str, str, bool]] = []

    def publish(self, title: str, body: str = "", *, draft: bool = False):
        self.published.append((title, body, draft))
        return type("R", (), {"url": "https://example.test/pr/7", "number": 7})()


def _author(decision: finalize.PubDecision) -> finalize.PrAuthor:
    return lambda _ctx: decision


# -- orchestrator PR author -------------------------------------------------


def test_orchestrator_pr_author_parses_llm_json() -> None:
    def completion(**_kw):
        content = ('{"publish": true, "title": "Fix auth bypass", '
                   '"body": "Preserves behaviour.", "rationale": "credible"}')
        return {"choices": [{"message": {"content": content}}]}

    author = finalize.orchestrator_pr_author("model-x", completion)
    d = author({"finding_id": "R-1"})
    assert d.publish and d.title == "Fix auth bypass" and d.body == "Preserves behaviour."


def test_orchestrator_pr_author_falls_back_on_error() -> None:
    def completion(**_kw):
        raise RuntimeError("provider down")

    d = finalize.orchestrator_pr_author("model-x", completion)({"finding_id": "R-1"})
    assert d.publish is True and d.body == "" and "provider down" not in d.body


def test_factual_footer_states_commits_and_caveat() -> None:
    footer = finalize._factual_footer("main", "a" * 40, "main-ARES", "b" * 40)
    assert "NOT independently verified" in footer
    assert "a" * 12 in footer and "b" * 12 in footer


# -- publication ------------------------------------------------------------


def test_finalize_publishes_orchestrator_draft_when_authorized() -> None:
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
        journal=j, publisher_factory=factory, authorized=True,
        pr_author=_author(finalize.PubDecision(True, "My PR", "The body.", "ok")),
    )
    actions = [a for a, _ in j.events]
    assert "pr_decision" in actions and "pr_published" in actions
    title, body, draft = captured[0].published[0]
    assert title == "My PR" and draft is True
    assert body.startswith("The body.") and "NOT independently verified" in body  # footer appended
    pub = next(p for a, p in j.events if a == "pr_published")
    assert pub["authored_by"] == "orchestrator" and pub["number"] == 7


def test_finalize_opens_one_cumulative_pr_for_multiple_repairs() -> None:
    j = _Journal()
    captured: list[_Publisher] = []

    def factory(root, selection):
        p = _Publisher(root, selection)
        captured.append(p)
        return p

    finalize.finalize_selected(
        selected=(_Repair("R-2", "b" * 40), _Repair("R-3", "b" * 40)),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, publisher_factory=factory, authorized=True,
        pr_author=_author(finalize.PubDecision(True, "PR", "Body.", "ok")),
    )
    pubs = [a for a, _ in j.events if a == "pr_published"]
    assert len(pubs) == 1  # ONE PR for the run, not one per repair
    pub = next(p for a, p in j.events if a == "pr_published")
    assert pub["findings"] == ["R-2", "R-3"]  # covers every review-selected finding
    assert len(captured) == 1 and len(captured[0].published) == 1


def test_finalize_does_not_publish_when_unauthorized() -> None:
    j = _Journal()
    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, publisher_factory=_Publisher, authorized=False,
        pr_author=_author(finalize.PubDecision(True, "My PR", "The body.", "ok")),
    )
    actions = [a for a, _ in j.events]
    assert "pr_decision" in actions and "pr_published" not in actions


def test_finalize_respects_orchestrator_decision_not_to_publish() -> None:
    j = _Journal()
    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, publisher_factory=_Publisher, authorized=True,
        pr_author=_author(finalize.PubDecision(False, "", "", "not ready")),
    )
    actions = [a for a, _ in j.events]
    assert "pr_decision" in actions and "pr_published" not in actions


# -- GitHub-CI feedback loop ------------------------------------------------


def test_finalize_ci_pass_stops_without_blue() -> None:
    j = _Journal()
    fixer_calls: list[dict] = []
    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, publisher_factory=_Publisher, authorized=True,
        pr_author=_author(finalize.PubDecision(True, "My PR", "Body.", "ok")),
        ci_poller=lambda _pr: finalize.CiStatus("pass", "all green"),
        blue_ci_fixer=lambda ctx: fixer_calls.append(ctx) or "nope",
        sleep=lambda _s: None,
    )
    states = [p["state"] for a, p in j.events if a == "ci_result"]
    assert states == ["pass"] and fixer_calls == []


def test_finalize_ci_fail_redelegates_to_blue_then_passes() -> None:
    j = _Journal()
    polls = iter([finalize.CiStatus("fail", "mvn test failed", "log tail"),
                  finalize.CiStatus("pass", "green now")])

    def fixer(ctx: dict) -> str:
        assert ctx["ci_log"] == "log tail" and ctx["pr"] == 7
        return "c" * 40  # new head pushed

    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, publisher_factory=_Publisher, authorized=True,
        pr_author=_author(finalize.PubDecision(True, "My PR", "Body.", "ok")),
        ci_poller=lambda _pr: next(polls),
        blue_ci_fixer=fixer, sleep=lambda _s: None,
    )
    states = [p["state"] for a, p in j.events if a == "ci_result"]
    assert states == ["fail", "pass"]
    fix = next(p for a, p in j.events if a == "ci_blue_fix")
    assert fix["fixed"] is True and fix["new_head"] == "c" * 40


def test_finalize_ci_fail_stops_when_blue_cannot_fix() -> None:
    j = _Journal()
    finalize.finalize_selected(
        selected=(_Repair("R-5", "b" * 40),),
        app_repo=Path("."), base_commit="a" * 40,
        github_repo="owner/demo", github_base="main",
        package_builder=lambda _h: _Package(),
        journal=j, publisher_factory=_Publisher, authorized=True,
        pr_author=_author(finalize.PubDecision(True, "My PR", "Body.", "ok")),
        ci_poller=lambda _pr: finalize.CiStatus("fail", "broken", "log"),
        blue_ci_fixer=lambda _ctx: None, sleep=lambda _s: None,
    )
    states = [p["state"] for a, p in j.events if a == "ci_result"]
    assert states == ["fail"]  # one round, Blue gave up, loop stops
    fix = next(p for a, p in j.events if a == "ci_blue_fix")
    assert fix["fixed"] is False


def test_default_authorized_gate() -> None:
    assert finalize.default_authorized({"ARES_PUBLISH_AUTHORIZED": "1"}) is True
    assert finalize.default_authorized({}) is False
