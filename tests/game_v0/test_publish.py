"""Publishing a game: the body comes from the log, and nothing is pushed unless asked."""

from __future__ import annotations

import pytest

from ares.app.pull_requests import PullRequestResult
from ares.game_v0 import publish as pub
from ares.game_v0.fakes import FakeBlue, FakeRed
from ares.game_v0.orchestrator import Game

from .conftest import DOC, NOTE, app_source, candidate, exploit, git

GOOD_DOC = {"app.py": app_source(doc="owner")}


def _game(repo, config, run_dir, blue_edits):
    red = FakeRed(explores=[[candidate(*DOC), candidate(*NOTE)]])
    return Game(config, red, FakeBlue(blue_edits), repo, run_dir, "t1").play()


class StubPublisher:
    """Stands in for PullRequestPublisher: records calls, touches nothing."""

    def __init__(self, root, selection):
        self.selection, self.calls = selection, []
        StubPublisher.last = self

    def prepare(self):
        self.calls.append("prepare")
        return "owner/repo", "origin", False

    def publish(self, title, body=""):
        self.calls.append("publish")
        return PullRequestResult("https://github.com/owner/repo/pull/7", True, "clean")


def test_body_reports_the_game_and_never_contains_an_exploit(repo, config, run_dir):
    log = _game(repo, config, run_dir, {"doc-idor": [GOOD_DOC], "note-idor": [{"README": "x"}]})
    body = pub.pr_body(log, agents="scripted")

    assert "Outcome: `incomplete`" in body and "Agents: scripted" in body
    assert "| IDOR on /doc | idor | /doc | fixed | 1 |" in body
    assert "## Still open" in body and "IDOR on /note" in body
    assert "before the game: **pass**" in body and "after the game: **pass**" in body
    for secret in ("id=2", "SECRET", exploit(DOC[1])):
        assert secret not in body
    assert pub.pr_title(log) == "ARES game t1: 1 verified security fix for feature-x"


def test_plan_is_the_default_and_pushes_nothing(repo, config, run_dir):
    log = _game(repo, config, run_dir, {"doc-idor": [GOOD_DOC], "note-idor": [GOOD_DOC]})
    drafted = []
    plan = pub.publish(repo, log, publisher_factory=StubPublisher,
                       mark_draft=lambda *a: drafted.append(a))

    assert plan["published"] is False and plan["url"] is None
    assert StubPublisher.last.calls == ["prepare"] and drafted == []
    selection = StubPublisher.last.selection
    assert (selection.base, selection.base_commit) == ("feature-x", log.base_commit)
    assert selection.head == log.game_branch
    assert selection.head_commit == git(repo, "rev-parse", log.game_branch)


def test_confirmed_publish_opens_one_pull_request_and_marks_it_draft(repo, config, run_dir):
    log = _game(repo, config, run_dir, {"doc-idor": [GOOD_DOC], "note-idor": [GOOD_DOC]})
    drafted = []
    result = pub.publish(repo, log, confirm=True, publisher_factory=StubPublisher,
                         mark_draft=lambda root, url: drafted.append(url))
    assert StubPublisher.last.calls == ["publish"]
    assert result["published"] and drafted == ["https://github.com/owner/repo/pull/7"]


def test_a_game_that_kept_no_fix_is_not_published(repo, config, run_dir):
    log = _game(repo, config, run_dir, {"doc-idor": [{"README": "x"}],
                                        "note-idor": [{"README": "x"}]})
    with pytest.raises(pub.NothingToPublish):
        pub.publish(repo, log, confirm=True, publisher_factory=StubPublisher)


def test_command_line_without_a_github_origin_reports_and_pushes_nothing(
    repo, config, run_dir, capsys
):
    _game(repo, config, run_dir, {"doc-idor": [GOOD_DOC], "note-idor": [GOOD_DOC]})
    code = pub.main(["--repo", str(repo), "--log", str(run_dir / "game.json")])
    assert code == 1 and "Not published" in capsys.readouterr().out
