"""The loop, played with fake agents. One test per scenario in the spec."""

from __future__ import annotations

import json

import pytest

from ares.game_v0.fakes import FakeBlue, FakeRed
from ares.game_v0.models import FixVerdict, Outcome, Status
from ares.game_v0.orchestrator import Game

from .conftest import DOC, DOC_VARIANT, FAKE, NOTE, app_source, candidate, git

GOOD_DOC = {"app.py": app_source(doc="owner")}
GOOD_BOTH = {"app.py": app_source(doc="owner", note="owner")}
NARROW_DOC = {"app.py": app_source(doc="narrow")}
DENY_ALL = {"app.py": app_source(doc="deny_all")}
WONT_START = {"app.py": "this is not python\n"}
NO_CHANGE: dict[str, str | None] = {}


def play(repo, config, run_dir, red, blue, run_id="t1"):
    return Game(config, red, blue, repo, run_dir, run_id).play()


def by_id(log):
    return {f.id: f for f in log.findings}


def test_two_findings_two_good_fixes_is_hardened(repo, config, run_dir):
    before = git(repo, "rev-parse", "feature-x")
    red = FakeRed(explores=[[candidate(*DOC), candidate(*NOTE)]])
    blue = FakeBlue({"doc-idor": [GOOD_DOC], "note-idor": [GOOD_BOTH]})
    log = play(repo, config, run_dir, red, blue)

    assert log.outcome is Outcome.HARDENED
    assert [f.status for f in log.findings] == [Status.FIXED, Status.FIXED]
    assert log.baseline_tests_passed and log.final_tests_passed
    # one commit per fix + one regression-test commit; the starting branch did not move
    assert git(repo, "rev-list", "--count", f"{before}..{log.game_branch}") == "3"
    assert git(repo, "rev-parse", "feature-x") == before
    assert red.explore_calls == 2  # the start, and one final sweep
    saved = json.loads((run_dir / "game.json").read_text())
    assert saved["outcome"] == "hardened"


def test_exploits_and_log_stay_out_of_the_branch_until_the_final_commit(repo, config, run_dir):
    red = FakeRed(explores=[[candidate(*DOC)]])
    log = play(repo, config, run_dir, red, FakeBlue({"doc-idor": [GOOD_DOC]}))
    fix_commit = by_id(log)["doc-idor"].fixed_by
    assert git(repo, "show", "--name-only", "--format=", fix_commit) == "app.py"
    tree = git(repo, "ls-tree", "-r", "--name-only", log.game_branch).splitlines()
    assert "tests/security/exploits/doc-idor" in tree
    assert not any("game.json" in name for name in tree)


def test_invented_finding_is_rejected_and_never_reaches_blue(repo, config, run_dir):
    red = FakeRed(explores=[[candidate(*DOC), candidate(*FAKE)]])
    blue = FakeBlue({"doc-idor": [GOOD_DOC]})
    log = play(repo, config, run_dir, red, blue)
    assert by_id(log)["made-up"].status is Status.REJECTED
    assert [r.finding_id for r in blue.requests] == ["doc-idor"]


def test_nothing_found(repo, config, run_dir):
    red = FakeRed(explores=[[candidate(*FAKE)]])
    blue = FakeBlue({})
    assert play(repo, config, run_dir, red, blue).outcome is Outcome.NOTHING_FOUND
    assert blue.requests == []


def test_failing_baseline_ends_the_game_before_any_agent_runs(repo, config, run_dir):
    (repo / "tests" / "check.py").write_text("import sys; sys.exit('already failing')\n")
    git(repo, "-c", "user.name=dev", "-c", "user.email=d@l", "commit", "-qam", "break tests")
    red, blue = FakeRed(explores=[[candidate(*DOC)]]), FakeBlue({})
    log = play(repo, config, run_dir, red, blue)
    assert log.outcome is Outcome.BASELINE_FAILED
    assert red.explore_calls == 0 and blue.requests == []


def test_blue_is_blind_by_default(repo, config, run_dir):
    red = FakeRed(explores=[[candidate(*DOC)]])
    blue = FakeBlue({"doc-idor": [GOOD_DOC]})
    play(repo, config, run_dir, red, blue)
    request = blue.requests[0]
    assert request.exploit is None
    assert "id=2" not in request.description
    assert request.protected_paths == ["tests/*", ".github/*"]


def test_known_exploit_exposure_is_a_setting(repo, config, run_dir):
    shown = config.model_copy(update={"blue_exposure": "known_exploit"})
    blue = FakeBlue({"doc-idor": [GOOD_DOC]})
    play(repo, shown, run_dir, FakeRed(explores=[[candidate(*DOC)]]), blue)
    assert "id=2" in (blue.requests[0].exploit or "")


@pytest.mark.parametrize(
    ("bad_edit", "verdict", "words"),
    [
        (WONT_START, FixVerdict.BROKEN, "did not start"),
        (DENY_ALL, FixVerdict.BROKEN, "developers' tests"),
        (NO_CHANGE, FixVerdict.TAMPERED, "empty"),
        ({"tests/check.py": "# tests removed\n"}, FixVerdict.TAMPERED, "protected"),
    ],
)
def test_bad_fix_is_discarded_and_the_retry_gets_a_diagnostic(
    repo, config, run_dir, bad_edit, verdict, words
):
    red = FakeRed(explores=[[candidate(*DOC)]])
    blue = FakeBlue({"doc-idor": [bad_edit, GOOD_DOC]})
    log = play(repo, config, run_dir, red, blue)

    fixes = [t for t in log.turns if t.kind == "fix"]
    assert [t.verdict for t in fixes] == [verdict.value, "fixed"]
    assert fixes[0].commit is None
    assert words in blue.requests[1].diagnostic
    assert blue.requests[1].exploit is None  # a diagnostic, never the payload
    assert by_id(log)["doc-idor"].attempts == 2
    assert log.outcome is Outcome.HARDENED


def test_blue_that_never_fixes_ends_incomplete_within_the_attempt_cap(repo, config, run_dir):
    before = git(repo, "rev-parse", "feature-x")
    red = FakeRed(explores=[[candidate(*DOC)]])
    blue = FakeBlue({"doc-idor": [{"README": "a change that fixes nothing\n"}]})
    log = play(repo, config, run_dir, red, blue)
    assert log.outcome is Outcome.INCOMPLETE
    assert by_id(log)["doc-idor"].status is Status.UNRESOLVED
    assert log.rounds == config.max_attempts_per_finding
    assert log.regression_commit is None
    assert git(repo, "rev-parse", log.game_branch) == before  # nothing was kept


def test_narrow_fix_is_caught_by_the_variant(repo, config, run_dir):
    red = FakeRed(
        explores=[[candidate(*DOC)]],
        variants={"doc-idor": [candidate(*DOC_VARIANT, variant_of="doc-idor")]},
    )
    blue = FakeBlue({"doc-idor": [NARROW_DOC], "doc-idor-v2": [GOOD_DOC]})
    log = play(repo, config, run_dir, red, blue)

    variant = by_id(log)["doc-idor-v2"]
    assert variant.variant_of == "doc-idor"
    assert variant.origin == "original"  # it also works on the base commit
    assert variant.status is Status.FIXED and variant.admitted_in_round == 1
    assert log.outcome is Outcome.HARDENED and log.rounds == 2
    assert red.bypass_calls == 2


def test_one_general_fix_closes_two_findings_with_one_blue_call(repo, config, run_dir):
    red = FakeRed(explores=[[candidate(*DOC), candidate(*NOTE)]])
    blue = FakeBlue({"doc-idor": [GOOD_BOTH]})
    log = play(repo, config, run_dir, red, blue)
    assert by_id(log)["note-idor"].status is Status.FIXED_INCIDENTALLY
    assert by_id(log)["note-idor"].fixed_by == by_id(log)["doc-idor"].fixed_by
    assert len(blue.requests) == 1
    assert log.outcome is Outcome.HARDENED


def test_a_fix_that_reopens_an_earlier_fix_is_not_kept(repo, config, run_dir):
    red = FakeRed(explores=[[candidate(*DOC), candidate(*NOTE)]])
    reopen = {"app.py": app_source(doc="none", note="owner")}
    blue = FakeBlue({"doc-idor": [GOOD_DOC], "note-idor": [reopen, GOOD_BOTH]})
    log = play(repo, config, run_dir, red, blue)
    note_turns = [t for t in log.turns if t.kind == "fix" and t.finding_id == "note-idor"]
    assert note_turns[0].verdict == "still_vulnerable"
    assert "doc-idor" in note_turns[0].failed_check
    assert log.outcome is Outcome.HARDENED


def test_round_cap(repo, config, run_dir):
    capped = config.model_copy(update={"max_rounds": 1})
    red = FakeRed(explores=[[candidate(*DOC)]])
    log = play(repo, capped, run_dir, red, FakeBlue({"doc-idor": [WONT_START]}))
    assert log.outcome is Outcome.CAPPED


def test_a_crash_leaves_a_readable_log(repo, config, run_dir):
    class Boom(FakeBlue):
        def remediate(self, request):
            if request.finding_id == "note-idor":
                raise RuntimeError("blue crashed")
            return super().remediate(request)

    red = FakeRed(explores=[[candidate(*DOC), candidate(*NOTE)]])
    with pytest.raises(RuntimeError):
        play(repo, config, run_dir, red, Boom({"doc-idor": [GOOD_DOC]}))
    saved = json.loads((run_dir / "game.json").read_text())
    assert saved["error"] == "RuntimeError: blue crashed"
    assert [t["verdict"] for t in saved["turns"] if t["kind"] == "fix"] == ["fixed"]


def test_the_same_game_twice_gives_the_same_history(repo, config, run_dir, tmp_path):
    def history(run_id):
        red = FakeRed(explores=[[candidate(*DOC), candidate(*NOTE)]])
        blue = FakeBlue({"doc-idor": [GOOD_DOC], "note-idor": [GOOD_BOTH]})
        log = play(repo, config, tmp_path / "runs" / run_id, red, blue, run_id)
        return (git(repo, "log", "--format=%s", f"{log.base_commit}..{log.game_branch}"),
                git(repo, "rev-parse", f"{log.game_branch}^{{tree}}"))

    assert history("a") == history("b")
