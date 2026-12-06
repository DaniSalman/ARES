"""The verifier: verdicts from executed code only, scope first."""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.findings import Verdict
from ares.game_v0.models import FixVerdict
from ares.game_v0.verifier import Verifier, paths_in_diff
from ares.scope import ScopeError

from .conftest import DOC, NOTE, app_source, exploit


def _exploit_file(tmp_path: Path, name: str, path: str) -> Path:
    file = tmp_path / name
    file.write_text(exploit(path))
    file.chmod(0o700)
    return file


def test_target_outside_the_allowlist_is_refused_before_anything_starts(repo, config):
    outside = config.model_copy(update={"target_url": "http://example.com:8080"})
    with pytest.raises(ScopeError), Verifier(outside).running(repo):
        pass


def test_finding_verdicts(repo, config, tmp_path):
    verifier = Verifier(config)
    real = _exploit_file(tmp_path, "real", DOC[1])
    made_up = _exploit_file(tmp_path, "made_up", "/doc?id=1&user=alice")
    verdicts = verifier.check_findings(repo, {"real": real, "made_up": made_up})
    assert verdicts == {"real": Verdict.CONFIRMED, "made_up": Verdict.REJECTED}


def test_dead_target_is_needs_validation_never_rejected(repo, config, tmp_path):
    (repo / "app.py").write_text("raise SystemExit(1)\n")
    real = _exploit_file(tmp_path, "real", DOC[1])
    assert Verifier(config).check_findings(repo, {"real": real}) == {
        "real": Verdict.NEEDS_VALIDATION
    }


@pytest.mark.parametrize(
    ("doc", "note", "expected"),
    [
        ("owner", "none", FixVerdict.FIXED),  # known-good fix
        ("none", "none", FixVerdict.STILL_VULNERABLE),  # known-bad: nothing changed
        ("deny_all", "none", FixVerdict.BROKEN),  # blocks the attack AND the owner
    ],
)
def test_fix_verdicts_on_known_good_and_bad_fixes(repo, config, tmp_path, doc, note, expected):
    (repo / "app.py").write_text(app_source(doc=doc, note=note))
    report = Verifier(config).check_fix(repo, _exploit_file(tmp_path, "doc", DOC[1]), {})
    assert report.verdict is expected


def test_app_that_does_not_start_is_broken(repo, config, tmp_path):
    (repo / "app.py").write_text("this is not python\n")
    report = Verifier(config).check_fix(repo, _exploit_file(tmp_path, "doc", DOC[1]), {})
    assert report.verdict is FixVerdict.BROKEN


def test_a_fix_that_reopens_an_old_hole_is_still_vulnerable(repo, config, tmp_path):
    (repo / "app.py").write_text(app_source(doc="owner", note="none"))
    report = Verifier(config).check_fix(
        repo,
        _exploit_file(tmp_path, "doc", DOC[1]),
        regressions={"note-idor": _exploit_file(tmp_path, "note", NOTE[1])},
    )
    assert report.verdict is FixVerdict.STILL_VULNERABLE
    assert "note-idor" in (report.failed_check or "")


def test_a_general_fix_reports_the_other_findings_it_closed(repo, config, tmp_path):
    (repo / "app.py").write_text(app_source(doc="owner", note="owner"))
    report = Verifier(config).check_fix(
        repo,
        _exploit_file(tmp_path, "doc", DOC[1]),
        regressions={},
        other_open={"note-idor": _exploit_file(tmp_path, "note", NOTE[1])},
    )
    assert report.verdict is FixVerdict.FIXED
    assert report.also_closed == ["note-idor"]


def test_protected_paths_are_detected_from_the_diff(config):
    diff = (
        "diff --git a/tests/check.py b/tests/check.py\n"
        "--- a/tests/check.py\n+++ b/tests/check.py\n@@ -1 +1 @@\n-x\n+y\n"
        "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+y\n"
    )
    assert paths_in_diff(diff) == {"tests/check.py", "app.py"}
    assert Verifier(config).tampered_paths(diff) == ["tests/check.py"]
