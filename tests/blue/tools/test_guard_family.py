"""The family rule and the unsupported ``run_tests`` rule (task 2.3, design §4.3 and §4.4).

Values come from task 0.2 (``labs/blue/V2_TOOLCHAIN_MEASUREMENT.json``): mvn/gradle/go/cargo/make
are absent from the sandbox images (exit 127, instantly, one output prefix); pytest, npm and,
since task 0.5b, dotnet RUN and their fast failures are code-dependent, so they are not in the
family list. The scripted family below is ``cargo`` (absent in every image)."""

from __future__ import annotations

from pathlib import Path

from v2fakes import Reply, failing, make_rig

ABSENT = "bash: line 1: cargo: command not found\n"
FILES = {"App.sln": "", "app.py": "x = 1\n"}


def _cargo(secs: float = 0.2, out: str = ABSENT) -> Reply:
    return failing(secs=secs, out=out, rc=127)


def test_two_instant_identical_failures_close_the_family_across_edits_and_arguments(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo())
    rig.call("shell", cmd="cargo fetch --locked")                 # call 1: fast failure 1
    assert "Same failure" in rig.call("shell", cmd="cargo fetch --locked")  # repeat guard
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")      # the edit resets the epoch
    rig.call("shell", cmd="cargo build --locked")                   # call 5: fast failure 2
    closed = rig.call("shell", cmd="cargo test --no-run")  # different arguments
    assert "[ARES guard] `cargo` failed instantly at calls 1 and 4 with the same error." in closed
    assert "does not run in this sandbox" in closed and "small self-contained script" in closed
    assert rig.ran == ["cargo fetch --locked", "cargo build --locked"]  # not invoked again
    assert rig.diag.guard["family"] == 1


def test_the_family_memory_survives_edits_and_every_later_call_of_the_family(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo())
    rig.call("shell", cmd="cargo fetch")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="cargo build")
    for i in range(3):
        rig.call("edit", path="app.py", old=f"x = {i + 2}", new=f"x = {i + 3}")
        assert "does not run in this sandbox" in rig.call("shell", cmd=f"cd src && cargo test {i}")
    assert len(rig.ran) == 2 and rig.diag.guard["family"] == 3


def test_a_slow_failure_does_not_count(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo(secs=1.0), fast_fail_s=1.0)  # not < 1.0
    for cmd in ("cargo fetch", "cargo build", "cargo test"):
        assert rig.call("shell", cmd=cmd).startswith("exit code 1")
    assert len(rig.ran) == 3 and rig.diag.guard["family"] == 0


def test_failures_with_different_output_prefixes_do_not_pair(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "cargo fetch": _cargo(out="error A\n"), "cargo build": _cargo(out="error B\n"),
        "cargo test": _cargo(out="error C\n"), "cargo package": _cargo(out="error D\n")})
    for cmd in ("cargo fetch", "cargo build", "cargo test", "cargo package"):
        assert rig.call("shell", cmd=cmd).startswith("exit code 1")  # nothing pairs: all run
    assert len(rig.ran) == 4 and rig.diag.guard["family"] == 0


def test_the_third_family_call_after_a_pair_of_identical_prefixes_is_answered(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "cargo fetch": _cargo(out="error A\n"), "cargo build": _cargo(out="error B\n"),
        "cargo test": _cargo(out="error A\n")})
    for cmd in ("cargo fetch", "cargo build", "cargo test"):
        rig.call("shell", cmd=cmd)  # restore and test share a prefix: the pair closes it
    assert "failed instantly at calls 1 and 3" in rig.call("shell", cmd="cargo package")


def test_a_different_family_is_unaffected(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo(), replies={"make": Reply(rc=0, out="ok\n")})
    rig.call("shell", cmd="cargo fetch")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="cargo build")
    assert "does not run" in rig.call("shell", cmd="cargo test")
    assert rig.call("shell", cmd="make").startswith("exit code 0")
    assert rig.call("shell", cmd="ls").startswith("exit code")
    assert rig.call("shell", cmd="python app.py").startswith("exit code")


def test_a_success_or_a_timeout_never_counts_as_a_fast_failure(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "cargo fetch": Reply(rc=0, out="restored\n", secs=0.1),
        "cargo build": Reply(rc=-1, out="", secs=0.1, timed_out=True)})
    for cmd in ("cargo fetch", "cargo build", "cargo fetch", "cargo build"):
        rig.call("shell", cmd=cmd)
    assert rig.call("shell", cmd="cargo test").startswith("exit code")
    assert rig.diag.guard["family"] == 0


def test_a_command_using_two_families_is_not_counted(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo())
    for i in range(3):
        rig.call("shell", cmd=f"cargo build {i} && make")
    assert len(rig.ran) == 3 and rig.diag.guard["family"] == 0


def test_the_threshold_is_a_knob(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo(), family_threshold=3)
    rig.call("shell", cmd="cargo fetch")                         # call 1: failure 1
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd="cargo build")                           # call 3: failure 2
    assert "does not run" not in rig.call("shell", cmd="cargo test")  # call 4: failure 3
    assert "failed instantly at calls 1, 3 and 4" in rig.call("shell", cmd="cargo package")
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


# --- dotnet runs since task 0.5b: a fast compile error is the model's, not the sandbox's --------


def test_a_fast_dotnet_compile_error_never_closes_a_toolchain_that_runs(tmp_path: Path) -> None:
    """QA live finding (2026-11-29, dotnet8 image): two ``error CS1002`` builds at 0.5 s with
    one output prefix closed the family, and the build that would have passed after the fix was
    answered "does not run in this sandbox". dotnet is not a family any more."""
    err = ("  Determining projects to restore...\n  All projects are up-to-date for restore.\n"
           "/workspace/Program.cs(1,31): error CS1002: ; expected [/workspace/App.csproj]\n")
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet build": failing(secs=0.5, out=err), "dotnet build -c Release": failing(
            secs=0.5, out=err), "dotnet build -v q": Reply(rc=0, out="Build succeeded.\n")})
    rig.call("shell", cmd="dotnet build")
    rig.call("shell", cmd="dotnet build -c Release")
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")           # the model's fix
    after = rig.call("shell", cmd="dotnet build -v q")
    assert after.startswith("exit code 0") and "does not run" not in after
    assert rig.ran == ["dotnet build", "dotnet build -c Release", "dotnet build -v q"]
    assert rig.diag.guard["family"] == 0 and rig.guard.closed_families() == {}
