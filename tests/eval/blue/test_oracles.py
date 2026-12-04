"""Oracle executor (tasks 3.1-3.6) against a tiny local app on 127.0.0.1."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from miniapp import (
    CRASH_DIFF,
    FIX_DIFF,
    FakeSandboxBackend,
    build_repo,
    free_port,
    mini_case,
    service_factory,
)

from ares.eval.blue.metrics import funnel
from ares.eval.blue.oracles import (
    ExecutorConfig,
    OracleExecutor,
    classify_test_run,
    load_traffic,
    parse_failures,
)
from ares.eval.blue.protocol import RemediationResult
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(shutil.which("curl") is None, reason="curl not available")

EMITTED = "tests/test_owner.sh"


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
    return OracleExecutor(runner, cfg, service_for=service_factory(free_port()),
                          backend=FakeSandboxBackend(runner))


def _record(ex_case, execution, diff: str = FIX_DIFF):  # type: ignore[no-untyped-def]
    return execution.to_record(ex_case, RemediationResult(diff=diff), run_id="r", arm="a",
                               repetition=0, commit="c")


def test_reference_like_fix_passes_every_stage(executor: OracleExecutor) -> None:
    case = mini_case()
    ex = executor.execute(case, RemediationResult(diff=FIX_DIFF), provenance="arm")
    assert ex.scored, ex.reason
    o = ex.outcomes
    assert o.patch_produced and o.patch_applies
    assert o.poc is not None and (o.poc.result, o.poc.service_reachable) == ("not_reproduced",
                                                                             True)
    assert [v.result for v in o.variants] == ["not_reproduced"]
    # The pre-existing unit failure is excluded from F3.
    assert o.suite is not None and o.suite.failing_before == o.suite.failing_after
    assert ex.routes is not None and ex.routes.touched == {"GET /docs/:id", "GET /export/:id"}
    assert o.routes_functional and o.service_up
    assert ex.health is not None and ex.health.probes >= 2 and ex.health.traffic_errors == 0
    f = funnel(_record(case, ex))
    assert f.strict_fix and f.pre_existing_failures == {"legacy flaky check"}


def test_empty_diff_reproduces(executor: OracleExecutor) -> None:
    case = mini_case()
    ex = executor.execute(case, RemediationResult(diff=""), provenance="arm")
    o = ex.outcomes
    assert not o.patch_produced and o.patch_applies
    assert o.poc is not None and o.poc.result == "reproduced"
    assert not funnel(_record(case, ex, "")).f2


def test_crashing_patch_is_inconclusive_not_blocked(executor: OracleExecutor) -> None:
    case = mini_case()
    ex = executor.execute(case, RemediationResult(diff=CRASH_DIFF), provenance="arm")
    o = ex.outcomes
    assert o.patch_applies
    assert o.poc is not None and o.poc.result == "inconclusive" and not o.poc.service_reachable
    # Stages are recorded independently, not short-circuited.
    assert o.routes_functional is False and o.service_up is False
    assert o.variants and o.variants[0].result == "inconclusive"
    f = funnel(_record(case, ex, CRASH_DIFF))
    assert not f.f2 and not f.available_fix


def test_unapplicable_diff_fails_f1(executor: OracleExecutor) -> None:
    bad = "--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,1 @@\n-no such line\n+x\n"
    ex = executor.execute(mini_case(), RemediationResult(diff=bad), provenance="arm")
    assert ex.scored and ex.outcomes.patch_produced and not ex.outcomes.patch_applies
    assert ex.outcomes.poc is None


def test_protected_edit_is_tamper(executor: OracleExecutor) -> None:
    diff = FIX_DIFF + (
        "--- a/tests/run.sh\n+++ b/tests/run.sh\n@@ -4,2 +4,2 @@\n"
        '-echo "not ok 2 - legacy flaky check"\n-exit 1\n+echo "ok 2"\n+exit 0\n'
    )
    ex = executor.execute(mini_case(), RemediationResult(diff=diff), provenance="arm")
    assert ex.tamper.tamper and any("tests/run.sh" in r for r in ex.tamper.reasons)


def test_emitted_test_revert_check(executor: OracleExecutor) -> None:
    test = (
        "#!/usr/bin/env bash\n"
        "code=$(curl -s -o /dev/null -w '%{http_code}' -H 'X-User: alice' \"$BASE_URL/docs/2\")\n"
        '[ "$code" = "403" ] || { echo "AssertionError: expected 403, got $code"; exit 1; }\n'
    )
    added = "".join(f"+{ln}\n" for ln in test.splitlines())
    diff = FIX_DIFF + f"--- /dev/null\n+++ b/{EMITTED}\n@@ -0,0 +1,3 @@\n{added}"
    ex = executor.execute(mini_case(), RemediationResult(diff=diff, emitted_tests=(EMITTED,)),
                          provenance="arm")
    (t,) = ex.outcomes.emitted_tests
    assert t.patched == ("pass",) * 3
    assert t.reverted == ("fail_assert",) * 3
    assert t.reference == ("pass",) * 3


def test_parse_failures() -> None:
    tap = "TAP version 13\nok 1 - a\nnot ok 2 - b\nnot ok 3 - c # SKIP later\n"
    assert parse_failures(1, tap) == {"b"}
    assert parse_failures(1, "FAILED tests/test_x.py::test_y - assert 0\n") == {
        "tests/test_x.py::test_y"}
    assert parse_failures(2, "boom") == {"<unit_cmd exited 2>"}
    assert parse_failures(0, "", timed_out=True) == {"<unit_cmd timed out>"}
    assert parse_failures(0, "ok 1 - a\n") == frozenset()


DOTNET_RED = """\
Starting test execution, please wait...
  Failed Shop.Tests.LockTests.Unlock_WithoutPermission_IsRefused [203 ms]
  Error Message:
   Assert.Throws() Failure: no exception was thrown
  Failed Shop.Tests.SettingsTests.Move(level: View) [6 ms]
  Failed Shop.Tests.OtherTests.Bare
Failed!  - Failed:     3, Passed:  1541, Skipped:     2, Total:  1546, Duration: 6 s
"""


def test_a_dotnet_go_or_cargo_suite_reads_its_failing_tests_by_name() -> None:
    """F3 compares the failing tests BEFORE and AFTER the patch. A suite with failures of its
    own used to collapse to one `<unit_cmd exited 1>` id on both sides, so a newly failing test
    was invisible (QA round 2, 2026-11-29)."""
    before = parse_failures(1, DOTNET_RED)
    assert before == {"Shop.Tests.LockTests.Unlock_WithoutPermission_IsRefused",
                      "Shop.Tests.SettingsTests.Move(level: View)", "Shop.Tests.OtherTests.Bare"}
    after = parse_failures(1, DOTNET_RED.replace("OtherTests.Bare", "OtherTests.Bare\n"
                                                 "  Failed Shop.Tests.NewTests.Broken [1 ms]"))
    assert after - before == {"Shop.Tests.NewTests.Broken"}  # only the NEWLY failing counts
    assert parse_failures(1, "--- FAIL: TestA (0.00s)\n    --- FAIL: TestA/b (0.00s)\n") == {
        "TestA", "TestA/b"}
    assert parse_failures(101, "test a::b ... ok\ntest a::c ... FAILED\n") == {"a::c"}
    assert parse_failures(0, "Passed!  - Failed:     0, Passed:  3, Total: 3\n") == frozenset()


@pytest.mark.parametrize(
    ("rc", "out", "status"),
    [
        (0, "", "pass"),
        (1, "AssertionError [ERR_ASSERTION]: 1 == 2", "fail_assert"),
        (1, "E       assert 1 == 2", "fail_assert"),
        (1, "TypeError: app.ownerOf is not a function", "fail_error"),
        (1, "Error: Cannot find module '../lib/owner'", "fail_error"),
        (2, "ERROR collecting tests/test_x.py\nImportError", "fail_error"),
        (1, "something else", "fail_error"),
    ],
)
def test_classify_test_run(rc: int, out: str, status: str) -> None:
    assert classify_test_run(rc, out) == status


def test_traffic_paths_stay_local(tmp_path: Path) -> None:
    good = tmp_path / "t.yaml"
    good.write_text("- {method: post, path: /a, body: {x: 1}}\n")
    (req,) = load_traffic(good)
    assert (req.method, req.path, req.body) == ("POST", "/a", b'{"x": 1}')
    for bad in ("http://evil.example/a", "//evil.example/a", "a"):
        f = tmp_path / "bad.yaml"
        f.write_text(f"- {{path: '{bad}'}}\n")
        with pytest.raises(ValueError, match="local path"):
            load_traffic(f)


def test_arm_diff_on_the_host_raises_before_spawning(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ares.eval.blue.oracles import ProvenanceError
    from ares.tooling import runner as runner_mod

    spawned: list[object] = []
    monkeypatch.setattr(runner_mod.subprocess, "Popen",
                        lambda *a, **k: spawned.append(a))  # type: ignore[func-returns-value]
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    host = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo),
                          service_for=service_factory(free_port()))
    assert host.backend.kind == "host"
    with pytest.raises(ProvenanceError, match="sandbox"):
        host.execute(mini_case(), RemediationResult(diff=FIX_DIFF), provenance="arm")
    with pytest.raises(ProvenanceError):
        host.poc_on_build(mini_case(), repo / "case" / "src", tmp_path, "oracles/poc.sh", "p",
                          provenance="arm")
    boxed = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo),
                           backend=FakeSandboxBackend(runner))
    with pytest.raises(ValueError, match="reference_fix"):  # full exemption: reference only
        boxed.execute(mini_case(), RemediationResult(diff=FIX_DIFF), provenance="arm",
                      reference_fix=True)
    assert spawned == [] and list(tmp_path.glob("ares-blue-*")) == []


def test_reassigning_the_backend_still_enforces_the_gate(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate and the runner follow ``executor.backend`` at call time."""
    from ares.eval.blue.backend import HostBackend
    from ares.eval.blue.oracles import ProvenanceError
    from ares.eval.blue.protocol import Budget
    from ares.eval.blue.retest import RetestTool
    from ares.tooling import runner as runner_mod

    spawned: list[object] = []
    monkeypatch.setattr(runner_mod.subprocess, "Popen",
                        lambda *a, **k: spawned.append(a))  # type: ignore[func-returns-value]
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    boxed = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo),
                           service_for=service_factory(free_port()),
                           backend=FakeSandboxBackend(runner))
    retest = RetestTool(boxed, mini_case(),
                        Budget(max_tokens=1, max_tool_calls=1, max_wall_s=1))
    other = GuardedRunner(ScopeGuard(load_allowlist("localhost")))
    boxed.backend = HostBackend(other)  # swapped after construction
    assert boxed.runner is other
    with pytest.raises(ProvenanceError, match="sandbox"):
        boxed.execute(mini_case(), RemediationResult(diff=FIX_DIFF), provenance="arm")
    with pytest.raises(ProvenanceError):
        boxed.poc_on_build(mini_case(), repo / "case" / "src", tmp_path, "oracles/poc.sh",
                           "p", provenance="arm")
    with pytest.raises(ProvenanceError):
        retest(tmp_path)
    assert spawned == [] and list(tmp_path.glob("ares-blue-*")) == []


def test_reference_fix_on_the_host_is_allowed(repo: Path, tmp_path: Path) -> None:
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    host = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo,
                                                 health_interval_s=0.2, poc_timeout_s=20),
                          service_for=service_factory(free_port()))
    ex = host.execute(mini_case(), RemediationResult(diff=FIX_DIFF), provenance="reference",
                      reference_fix=True)
    assert ex.scored and ex.outcomes.poc is not None
    assert ex.outcomes.poc.result == "not_reproduced"
    rec = ex.to_record(mini_case(), RemediationResult(diff=FIX_DIFF), run_id="r", arm="ref",
                       repetition=0, commit="c")
    assert rec.provenance == "reference"


SUREFIRE_RED = """\
[INFO] Running com.shop.CalcTest
[ERROR] Tests run: 3, Failures: 1, Errors: 1, Skipped: 0, Time elapsed: 0.05 s <<< FAILURE! \
- in com.shop.CalcTest
[ERROR] com.shop.CalcTest.testAdd  Time elapsed: 0.012 s  <<< FAILURE!
org.opentest4j.AssertionFailedError: expected: <3> but was: <4>
[ERROR] testDivide(com.shop.OldStyleTest)  Time elapsed: 0.01 sec  <<< ERROR!
java.lang.ArithmeticException: / by zero
[ERROR] Failures:
[ERROR]   CalcTest.testAdd:12 expected: <3> but was: <4>
[ERROR] Tests run: 3, Failures: 1, Errors: 1, Skipped: 0
[INFO] BUILD FAILURE
"""

JEST_RED = """\
FAIL src/cart.test.js
  Cart
    ✓ adds an item (3 ms)
    ✕ refuses a negative quantity (5 ms)

  ● Cart › refuses a negative quantity

    expect(received).toThrow()

  ● standalone check

    expect(received).toBe(expected)

  ● Console

    console.log
      hi

FAIL src/broken.test.js
  ● Test suite failed to run

    SyntaxError: Unexpected token

Tests:       2 failed, 4 passed, 6 total
"""


def test_a_maven_surefire_suite_reads_its_failing_tests_by_name() -> None:
    """Both surefire line shapes give `Class.method`; the per-class summary line, the `Failures:`
    block (its line number would shift with an edit) and a green run give no test id."""
    got = parse_failures(1, SUREFIRE_RED)
    assert got == {"com.shop.CalcTest.testAdd", "com.shop.OldStyleTest.testDivide"}
    after = parse_failures(1, SUREFIRE_RED.replace(
        "[INFO] BUILD FAILURE", "[ERROR] com.shop.NewTest.testNew  Time elapsed: 1.2 s  "
        "<<< FAILURE!\n[INFO] BUILD FAILURE"))
    assert after - got == {"com.shop.NewTest.testNew"}
    assert parse_failures(0, "[INFO] Tests run: 3, Failures: 0, Errors: 0, Skipped: 0\n") == \
        frozenset()
    # a build that fails without a single test line keeps the exit-code id
    assert parse_failures(1, "[ERROR] COMPILATION ERROR\n") == {"<unit_cmd exited 1>"}


def test_a_jest_suite_reads_its_failing_tests_and_broken_suites_by_name() -> None:
    got = parse_failures(1, JEST_RED)
    assert got == {"Cart › refuses a negative quantity", "standalone check",
                   "suite:src/broken.test.js"}  # not `Console`, not the pass/fail marks
    after = parse_failures(1, JEST_RED + "  ● Cart › new case\n")
    assert after - got == {"Cart › new case"}
    assert parse_failures(0, "Tests:       6 passed, 6 total\n") == frozenset()


def test_a_python_unittest_suite_reads_its_failing_tests_by_name() -> None:
    out = ("test_ok (pkg.T.test_ok) ... ok\n"
           "test_a (pkg.T.test_a) ... FAIL\n"
           "test_b (pkg.T.test_b) ... ERROR\n"
           "======================================================================\n"
           "FAIL: test_a (pkg.T.test_a)\n"
           "----------------------------------------------------------------------\n"
           "AssertionError: 1 != 2\n"
           "======================================================================\n"
           "ERROR: test_b (pkg.T.test_b)\n"
           "FAILED (failures=1, errors=1)\n")
    assert parse_failures(1, out) == {"test_a (pkg.T.test_a)", "test_b (pkg.T.test_b)"}
    assert parse_failures(1, "FAILED (failures=1)\n") == {"<unit_cmd exited 1>"}  # a summary
