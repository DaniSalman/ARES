"""The family rule and the unsupported ``run_tests`` rule (task 2.3, design §4.3 and §4.4).

Values come from task 0.2 (``labs/blue/V2_TOOLCHAIN_MEASUREMENT.json``): dotnet fails
instantly with one output prefix on restore, build and test; mvn/gradle/go/cargo/make are
absent (exit 127); pytest and npm are code-dependent and not in the family list."""

from __future__ import annotations

from pathlib import Path

from v2fakes import Reply, failing, make_rig

NUGET = ("System.IO.IOException: The system cannot open the device or file specified. "
         "'NuGet-Migrations'\n")
FILES = {"App.sln": "", "app.py": "x = 1\n"}


def _dotnet(secs: float = 0.2, out: str = NUGET) -> Reply:
    return failing(secs=secs, out=out)


def test_two_instant_identical_failures_close_the_family_across_edits_and_arguments(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_dotnet())
    rig.call("shell", cmd="dotnet restore App.sln")                 # call 1: fast failure 1
    assert "Same failure" in rig.call("shell", cmd="dotnet restore App.sln")  # repeat guard
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")      # the edit resets the epoch
    rig.call("shell", cmd="dotnet build App.sln")                   # call 5: fast failure 2
    closed = rig.call("shell", cmd="dotnet test App.sln --no-build")  # different arguments
    assert "[ARES guard] `dotnet` failed instantly at calls 1 and 4 with the same error." in closed
    assert "does not run in this sandbox" in closed and "small self-contained script" in closed
    assert rig.ran == ["dotnet restore App.sln", "dotnet build App.sln"]  # not invoked again
    assert rig.diag.guard["family"] == 1


def test_the_family_memory_survives_edits_and_every_later_call_of_the_family(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_dotnet())
    rig.call("shell", cmd="dotnet restore")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="dotnet build")
    for i in range(3):
        rig.call("edit", path="app.py", old=f"x = {i + 2}", new=f"x = {i + 3}")
        assert "does not run in this sandbox" in rig.call("shell", cmd=f"cd src && dotnet test {i}")
    assert len(rig.ran) == 2 and rig.diag.guard["family"] == 3


def test_a_slow_failure_does_not_count(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_dotnet(secs=1.0), fast_fail_s=1.0)  # not < 1.0
    for cmd in ("dotnet restore", "dotnet build", "dotnet test"):
        assert rig.call("shell", cmd=cmd).startswith("exit code 1")
    assert len(rig.ran) == 3 and rig.diag.guard["family"] == 0


def test_failures_with_different_output_prefixes_do_not_pair(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet restore": _dotnet(out="error A\n"), "dotnet build": _dotnet(out="error B\n"),
        "dotnet test": _dotnet(out="error C\n"), "dotnet pack": _dotnet(out="error D\n")})
    for cmd in ("dotnet restore", "dotnet build", "dotnet test", "dotnet pack"):
        assert rig.call("shell", cmd=cmd).startswith("exit code 1")  # nothing pairs: all run
    assert len(rig.ran) == 4 and rig.diag.guard["family"] == 0


def test_the_third_family_call_after_a_pair_of_identical_prefixes_is_answered(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet restore": _dotnet(out="error A\n"), "dotnet build": _dotnet(out="error B\n"),
        "dotnet test": _dotnet(out="error A\n")})
    for cmd in ("dotnet restore", "dotnet build", "dotnet test"):
        rig.call("shell", cmd=cmd)  # restore and test share a prefix: the pair closes it
    assert "failed instantly at calls 1 and 3" in rig.call("shell", cmd="dotnet pack")


def test_a_different_family_is_unaffected(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_dotnet(), replies={"make": Reply(rc=0, out="ok\n")})
    rig.call("shell", cmd="dotnet restore")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="dotnet build")
    assert "does not run" in rig.call("shell", cmd="dotnet test")
    assert rig.call("shell", cmd="make").startswith("exit code 0")
    assert rig.call("shell", cmd="ls").startswith("exit code")
    assert rig.call("shell", cmd="python app.py").startswith("exit code")


def test_a_success_or_a_timeout_never_counts_as_a_fast_failure(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet restore": Reply(rc=0, out="restored\n", secs=0.1),
        "dotnet build": Reply(rc=-1, out="", secs=0.1, timed_out=True)})
    for cmd in ("dotnet restore", "dotnet build", "dotnet restore", "dotnet build"):
        rig.call("shell", cmd=cmd)
    assert rig.call("shell", cmd="dotnet test").startswith("exit code")
    assert rig.diag.guard["family"] == 0


def test_a_command_using_two_families_is_not_counted(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_dotnet())
    for i in range(3):
        rig.call("shell", cmd=f"dotnet build {i} && make")
    assert len(rig.ran) == 3 and rig.diag.guard["family"] == 0


def test_the_threshold_is_a_knob(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_dotnet(), family_threshold=3)
    rig.call("shell", cmd="dotnet restore")                         # call 1: failure 1
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="dotnet build")                           # call 3: failure 2
    assert "does not run" not in rig.call("shell", cmd="dotnet test")  # call 4: failure 3
    assert "failed instantly at calls 1, 3 and 4" in rig.call("shell", cmd="dotnet pack")
    assert len(rig.ran) == 3


def test_absent_toolchains_exit_127_fast_are_closed_too(tmp_path: Path) -> None:
    out = "bash: line 1: mvn: command not found\n"
    rig = make_rig(tmp_path, FILES, default=failing(secs=0.05, out=out, rc=127))
    rig.call("shell", cmd="mvn -q package")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="mvn -q test")
    assert "`mvn` failed instantly" in rig.call("shell", cmd="./mvnw verify")


def test_test_runners_are_code_dependent_and_not_in_the_family_list(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(secs=0.1, out="FAILED test_a\n", rc=1))
    for i in range(4):
        rig.call("edit", path="app.py", old=f"x = {i + 1}", new=f"x = {i + 2}")
        assert rig.call("shell", cmd=f"pytest -q -k t{i}").startswith("exit code 1")
        assert rig.call("shell", cmd=f"npm test -- {i}").startswith("exit code 1")
    assert rig.diag.guard["family"] == 0


# --- run_tests in a workspace without a runner (design §4.4) ---------------------------


def test_the_first_unsupported_refusal_is_in_full_and_later_ones_are_short(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    first = rig.call("run_tests", selector="")
    assert first.startswith("error: no test runner detected (no pytest config")
    second = rig.call("run_tests", selector="tests/x.py")  # whatever the selector or epoch
    assert second.startswith(
        "[ARES guard] Same failure as call 1: run_tests found no test runner")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    third = rig.call("run_tests", selector="")
    assert third.startswith("[ARES guard] Same failure as call 1")
    assert rig.ran == [] and rig.diag.guard["run_tests_unsupported"] == 2


def test_a_test_config_appearing_resets_the_unsupported_rule(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    rig.call("run_tests", selector="")
    assert "[ARES guard]" in rig.call("run_tests", selector="")
    rig.call("write", path="pytest.ini", text="[pytest]\n")
    ran = rig.call("run_tests", selector="")
    assert ran.startswith("exit code 0") and len(rig.ran) == 1


def test_an_internal_error_in_the_unsupported_rule_fails_open(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    rig.call("run_tests", selector="")

    def boom() -> None:
        raise RuntimeError("bug")

    rig.guard.check_unsupported = boom  # type: ignore[method-assign]
    assert rig.call("run_tests", selector="").startswith("error: no test runner detected")
    assert rig.diag.guard["internal_errors"] == 1
