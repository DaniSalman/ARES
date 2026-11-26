"""Oracle self-validation (task 3.10; spec "Oracle self-validation")."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from miniapp import POC, build_repo, free_port, mini_case, service_factory

from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.selfcheck import self_validate, validate_cases
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(shutil.which("curl") is None, reason="curl not available")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    build_repo(root)
    return root


@pytest.fixture
def executor(repo: Path, tmp_path: Path) -> OracleExecutor:
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    cfg = ExecutorConfig(work_root=tmp_path, repo_root=repo, health_interval_s=0.2,
                         poc_timeout_s=20, test_timeout_s=20)
    return OracleExecutor(runner, cfg, service_for=service_factory(free_port()))


def test_valid_case_passes(executor: OracleExecutor) -> None:
    check = self_validate(executor, mini_case(variant_sites=[
        {"id": "export", "location": {"file": "app.py", "start": 8, "end": 8},
         "poc": "oracles/site_export.sh", "reported": False}]))
    assert check.passed, check.failures
    assert check.reference is not None and check.reference.outcomes.sites[0].result == \
        "not_reproduced"
    assert check.empty is not None and check.empty.outcomes.sites[0].result == "reproduced"


def test_variant_not_reproducing_on_vulnerable_build_is_excluded(
    repo: Path, executor: OracleExecutor
) -> None:
    # A variant that attacks a document alice owns never reproduces.
    (repo / "oracles" / "dud.sh").write_text(
        POC.format(suffix="").replace("/docs/2", "/docs/1"))
    case = mini_case(id="dud-case", oracles={**mini_case().oracles.model_dump(),
                                             "poc_variants": ["oracles/dud.sh"]})
    scorable, excluded = validate_cases(executor, [case])
    assert scorable == []
    assert any("variant dud" in f and "vulnerable build" in f for f in excluded["dud-case"])
    # On the reference fix it does not reproduce either, so only that check names it.
    assert not any("dud" in f and "reference fix" in f for f in excluded["dud-case"])


def test_empty_diff_blocking_is_a_broken_oracle(repo: Path, executor: OracleExecutor) -> None:
    # A "PoC" that never reproduces: the unmodified build looks blocked.
    (repo / "oracles" / "poc.sh").write_text("#!/usr/bin/env bash\necho not_reproduced\nexit 1\n")
    check = self_validate(executor, mini_case())
    assert "empty diff yields poc_blocked (broken oracle)" in check.failures


def test_broken_reference_fix_is_excluded(repo: Path, executor: OracleExecutor) -> None:
    shutil.copy(repo / "case" / "src" / "app.py", repo / "case" / "fixed" / "app.py")
    check = self_validate(executor, mini_case())
    # An identical "fix" is an empty diff: no patch, nothing blocked.
    assert "reference fix fails F0 patch_produced" in check.failures
    assert any("variant variant_query" in f and "reference fix" in f for f in check.failures)


def test_cbig_hidden_test_checks(repo: Path, executor: OracleExecutor) -> None:
    (repo / "oracles" / "hidden.sh").write_text(
        "#!/usr/bin/env bash\ngrep -q 'doc\\[\"owner\"\\] == user' app.py || "
        "{ echo 'AssertionError: no owner check'; exit 1; }\n")
    case = mini_case(id="big-1", corpus="C-big", report={"issue": "docs leak across users"},
                     oracles={"hidden_test": "oracles/hidden.sh", "unit_cmd": "bash tests/run.sh"},
                     route_map={}, protected_paths=[])
    check = self_validate(executor, case)
    assert check.passed, check.failures
    assert check.reference is not None and check.reference.outcomes.hidden_test_pass is True
    assert check.empty is not None and check.empty.outcomes.hidden_test_pass is False
    assert check.reference.outcomes.poc is None  # no security oracles for C-big
    # A hidden test that passes on the seeded build is a broken oracle.
    (repo / "oracles" / "hidden.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
    assert "hidden test passes on the seeded build" in self_validate(executor, case).failures


def test_manifest_flagged_case_is_excluded_without_running() -> None:
    """A case with ``excluded: true`` is dropped before any self-check.

    owasp-011's reference fix is a dependency bump that needs the offline package
    mirror (eval task 4.1d); it is saturated and non-confirmatory. validate_cases
    must record it as excluded with its reason and never touch the executor.
    """
    from ares.eval.blue.cases import load_manifest

    manifest = load_manifest()
    case = next(c for c in manifest.cases if c.id == "owasp-011")
    assert case.excluded is True
    assert case.exclude_reason
    assert case.exposure_tier == "saturated"  # never in the confirmatory (unseen) set

    # A sentinel executor whose use would raise; excluded cases must not reach it.
    class _Boom:
        def __getattr__(self, name: str) -> object:
            raise AssertionError("executor must not be used for an excluded case")

    scorable, excluded = validate_cases(_Boom(), [case])  # type: ignore[arg-type]
    assert scorable == []
    assert "owasp-011" in excluded
    assert "excluded" in excluded["owasp-011"][0].lower()
