"""The family rule (task 2.3, design §4.3) and the unsupported ``run_tests`` rule (§4.4).

The family rule is keyed on an error SIGNATURE (exit 127 or ``command not found`` for the
toolchain, NuGet NU1301, NETSDK1004, a missing SDK, a read-only filesystem, no network), never on
how long the command took: ``dotnet``, ``npm`` and ``pytest`` RUN in the sandbox and their
model-caused failures (a compile error, a failing test) have no signature, so they never count
(QA, 2026-11-29: a duration rule closed ``dotnet`` on two fast ``CS1002`` builds, then refused a
build that would have passed). Task 0.2 values (``labs/blue/V2_TOOLCHAIN_MEASUREMENT.json``):
``mvn``/``gradle``/``go``/``cargo``/``make`` are absent from the images (exit 127). The scripted
family below is mostly ``cargo`` (absent in every image)."""

from __future__ import annotations

from pathlib import Path

from v2fakes import Reply, failing, make_rig

from ares.blue.tools.guard import env_signature

ABSENT = "bash: line 1: cargo: command not found\n"
FILES = {"App.sln": "", "app.py": "x = 1\n"}
NU1301 = ("  Determining projects to restore...\n/workspace/App.csproj : error NU1301: Unable to "
          "load the service index for source https://api.nuget.org/v3/index.json. "
          "[/workspace/App.sln]\n")
CS1002 = ("  Determining projects to restore...\n  All projects are up-to-date for restore.\n"
          "/workspace/Program.cs(1,31): error CS1002: ; expected [/workspace/App.csproj]\n")


def _cargo(secs: float = 0.2, out: str = ABSENT) -> Reply:
    return failing(secs=secs, out=out, rc=127)


def _edit(rig, i: int = 0) -> None:  # type: ignore[no-untyped-def]
    rig.call("edit", path="app.py", old=f"x = {i + 1}", new=f"x = {i + 2}")


def test_two_identical_signatures_close_the_family_across_edits_and_arguments(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo())
    rig.call("shell", cmd="cargo fetch --locked")                 # call 1: command-not-found
    _edit(rig)                                                     # the edit resets the epoch
    rig.call("shell", cmd="cargo build --locked")                  # call 3: the same signature
    closed = rig.call("shell", cmd="cargo test --no-run")          # different arguments
    assert ("[ARES guard] `cargo` failed with the same environment error (command-not-found) "
            "at calls 1 and 3.") in closed
    assert "does not run in this sandbox" in closed and "small self-contained script" in closed
    assert rig.ran == ["cargo fetch --locked", "cargo build --locked"]  # not invoked again
    assert rig.diag.guard["family"] == 1
    assert rig.guard.closed_signatures() == {"cargo": "command-not-found"}


def test_the_family_memory_of_an_absent_toolchain_survives_edits_and_every_later_call(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo())
    rig.call("shell", cmd="cargo fetch")
    _edit(rig)
    rig.call("shell", cmd="cargo build")
    for i in range(3):
        _edit(rig, i + 1)
        assert "does not run in this sandbox" in rig.call("shell", cmd=f"cd src && cargo test {i}")
    assert len(rig.ran) == 2 and rig.diag.guard["family"] == 3


def test_the_duration_decides_nothing_only_the_signature_does(tmp_path: Path) -> None:
    """A slow environment failure (NuGet at 12 s) closes dotnet; fast errors of the model's
    own (rustc, 0.01 s) never close cargo."""
    slow = make_rig(tmp_path / "a", FILES, default=failing(secs=12.0, out=NU1301))
    slow.call("shell", cmd="dotnet restore")
    slow.call("shell", cmd="dotnet build")
    assert "(NU1301) at calls 1 and 2" in slow.call("shell", cmd="dotnet test")
    assert slow.ran == ["dotnet restore", "dotnet build"]
    fast = make_rig(tmp_path / "b", FILES, default=failing(
        secs=0.01, out="error[E0308]: mismatched types\n --> src/main.rs:2:5\n"))
    for cmd in ("cargo build", "cargo test", "cargo check", "cargo run"):
        assert fast.call("shell", cmd=cmd).startswith("exit code 1")
    assert len(fast.ran) == 4 and fast.diag.guard["family"] == 0


def test_failures_with_different_signatures_do_not_pair(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet restore": failing(out=NU1301), "dotnet build": failing(
            out="error NETSDK1004: Assets file '/workspace/obj/project.assets.json' not found.\n"),
        "dotnet test": failing(out="Unhandled exception. System.IO.IOException\n"),
        "dotnet run": failing(out=CS1002)})
    for cmd in ("dotnet restore", "dotnet build", "dotnet test", "dotnet run"):
        assert rig.call("shell", cmd=cmd).startswith("exit code 1")  # nothing pairs: all run
    assert len(rig.ran) == 4 and rig.diag.guard["family"] == 0


def test_the_third_family_call_after_a_pair_of_identical_signatures_is_answered(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet restore": failing(out=NU1301), "dotnet build": failing(out=CS1002),
        "dotnet test": failing(out=NU1301.replace("App.csproj", "Tests.csproj"))})
    for cmd in ("dotnet restore", "dotnet build", "dotnet test"):
        rig.call("shell", cmd=cmd)  # restore and test share NU1301 (text differs): the pair closes
    assert "(NU1301) at calls 1 and 3" in rig.call("shell", cmd="dotnet publish")


def test_a_different_family_is_unaffected(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo(), replies={"make": Reply(rc=0, out="ok\n")})
    rig.call("shell", cmd="cargo fetch")
    _edit(rig)
    rig.call("shell", cmd="cargo build")
    assert "does not run" in rig.call("shell", cmd="cargo test")
    assert rig.call("shell", cmd="make").startswith("exit code 0")
    assert rig.call("shell", cmd="ls").startswith("exit code")
    assert rig.call("shell", cmd="python app.py").startswith("exit code")


def test_a_success_or_a_timeout_never_counts(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "cargo fetch": Reply(rc=0, out="restored\n", secs=0.1),
        "cargo build": Reply(rc=-1, out=ABSENT, secs=0.1, timed_out=True)})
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
    rig.call("shell", cmd="cargo fetch")                         # call 1: signature 1
    _edit(rig)
    rig.call("shell", cmd="cargo build")                           # call 3: signature 2
    assert "does not run" not in rig.call("shell", cmd="cargo test")  # call 4: signature 3
    assert "at calls 1, 3 and 4" in rig.call("shell", cmd="cargo package")
    assert len(rig.ran) == 3


def test_absent_toolchains_exit_127_are_closed_too(tmp_path: Path) -> None:
    out = "bash: line 1: mvn: command not found\n"
    rig = make_rig(tmp_path, FILES, default=failing(secs=0.05, out=out, rc=127))
    rig.call("shell", cmd="mvn -q package")
    _edit(rig)
    rig.call("shell", cmd="mvn -q test")
    assert "`mvn` failed with the same environment error" in rig.call("shell", cmd="./mvnw verify")


def test_a_bare_exit_127_counts_only_when_the_toolchain_was_the_only_command(
        tmp_path: Path) -> None:
    quiet = make_rig(tmp_path / "a", FILES, default=failing(out="", rc=127))
    quiet.call("shell", cmd="cd src && cargo build 2>/dev/null")
    quiet.call("shell", cmd="cargo test 2>/dev/null")
    assert "(command-not-found)" in quiet.call("shell", cmd="cargo run")
    other = make_rig(tmp_path / "b", FILES, default=failing(
        out="bash: line 1: ./check.sh: No such file or directory\n", rc=127))
    for i in range(3):  # cargo ran; the LATER command was absent: not the toolchain's fault
        assert other.call("shell", cmd=f"cargo build {i} && ./check.sh").startswith("exit code")
    assert len(other.ran) == 3 and other.diag.guard["family"] == 0


def test_a_missing_tool_inside_a_toolchain_is_not_the_toolchains_absence(tmp_path: Path) -> None:
    out = "bash: line 1: gcc: command not found\nmake: *** [all] Error 127\n"
    rig = make_rig(tmp_path, FILES, default=failing(out=out, rc=2))
    for i in range(3):
        assert rig.call("shell", cmd=f"make all{i}").startswith("exit code 2")
    assert len(rig.ran) == 3 and rig.diag.guard["family"] == 0


def test_test_runners_are_never_closed_by_the_models_own_failures(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(secs=0.1, out="FAILED test_a\n", rc=1))
    for i in range(4):
        _edit(rig, i)
        assert rig.call("shell", cmd=f"pytest -q -k t{i}").startswith("exit code 1")
        assert rig.call("shell", cmd=f"npm test -- {i}").startswith("exit code 1")
    assert rig.diag.guard["family"] == 0


def test_an_absent_test_runner_or_no_network_for_npm_is_an_environment_failure(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={
        "pytest -q": failing(out="bash: line 1: pytest: command not found\n", rc=127),
        "pytest -q -x": failing(out="bash: line 1: pytest: command not found\n", rc=127),
        "npm install": failing(out="npm ERR! code ENOTFOUND\nnpm ERR! errno ENOTFOUND\n"),
        "npm ci": failing(out="npm ERR! code ENOTFOUND\nnpm ERR! errno ENOTFOUND\n")})
    rig.call("shell", cmd="pytest -q")
    rig.call("shell", cmd="pytest -q -x")
    assert "`pytest` failed" in rig.call("shell", cmd="pytest")
    rig.call("shell", cmd="npm install")
    rig.call("shell", cmd="npm ci")
    assert "(no-network)" in rig.call("shell", cmd="npm run build")


# --- a signature that depends on the project reopens the family after an edit -------------------


def test_a_project_dependent_signature_lets_the_family_run_once_after_an_edit(
        tmp_path: Path) -> None:
    fixed = "Build succeeded.\n"
    rig = make_rig(tmp_path, {**FILES, "A.csproj": "<PackageReference/>\n"},
                   default=failing(secs=12.0, out=NU1301))
    rig.call("shell", cmd="dotnet restore")
    rig.call("shell", cmd="dotnet build")
    assert "(NU1301)" in rig.call("shell", cmd="dotnet test")            # closed
    rig.call("write", path="A.csproj", text="<Project/>\n")              # the model's fix
    rig.sandbox.replies["dotnet build -v q"] = Reply(rc=0, out=fixed)
    after = rig.call("shell", cmd="dotnet build -v q")
    assert after.startswith("exit code 0") and fixed in after           # ran, not refused
    # an edit that does not fix it: ONE more try, then closed again at once
    rig.call("shell", cmd="dotnet restore")                              # runs, NU1301 again
    assert "(NU1301) at calls" in rig.call("shell", cmd="dotnet pack")
    assert rig.ran.count("dotnet restore") == 2


def test_an_absent_toolchain_stays_closed_after_edits(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=_cargo())
    rig.call("shell", cmd="cargo build")
    rig.call("shell", cmd="cargo test")
    _edit(rig)
    rig.call("write", path="Cargo.toml", text="[package]\n")
    assert "(command-not-found)" in rig.call("shell", cmd="cargo build --release")
    assert rig.guard.closed_signatures() == {"cargo": "command-not-found"}


def test_a_missing_sdk_or_read_only_filesystem_is_an_environment_failure(tmp_path: Path) -> None:
    sdk = make_rig(tmp_path / "a", FILES, default=failing(out="No .NET SDKs were found.\n"))
    sdk.call("shell", cmd="dotnet build")
    sdk.call("shell", cmd="dotnet test")
    assert "(missing-sdk)" in sdk.call("shell", cmd="dotnet run")
    mvn = make_rig(tmp_path / "b", FILES, default=failing(
        out="FileSystemException: /opt/m2/repository: Read-only file system\n"))
    mvn.call("shell", cmd="mvn package")
    mvn.call("shell", cmd="mvn test")
    assert "(read-only-filesystem)" in mvn.call("shell", cmd="mvn verify")


def test_env_signature_is_pure_and_names_nothing_for_the_models_errors() -> None:
    assert env_signature("cargo", "cargo build", 127, "").name == "command-not-found"  # type: ignore[union-attr]
    assert env_signature("dotnet", "dotnet build", 1, CS1002) is None
    assert env_signature("dotnet", "dotnet build", 1, NU1301).name == "NU1301"  # type: ignore[union-attr]
    assert env_signature("make", "make", 2, "bash: line 1: gcc: command not found\n") is None
    assert env_signature("pytest", "pytest", 1, "E   ModuleNotFoundError: no module 'x'") is None
    assert env_signature("cargo", "cargo build", 1, "") is None


# --- exit status hidden by a pipe (`cmd | tail`) -------------------------------------------


def test_a_failing_build_piped_into_tail_is_still_a_repeat_and_the_model_sees_it_unchanged(
        tmp_path: Path) -> None:
    cmd = "dotnet build 2>&1 | tail -5"
    body = "/workspace/Program.cs(1,31): error CS1002: ; expected\nBuild FAILED.\n"
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out=body, secs=6.0))
    first = rig.call("shell", cmd=cmd)
    assert first == f"exit code 0\n{body}"                  # the status and the output are tail's
    assert rig.call("shell", cmd="dotnet build  | head -3") == first  # same signature: it runs
    third = rig.call("shell", cmd=cmd)  # the same masked failure twice with nothing changed
    assert "Same failure as call 2 (exit code 0, hidden by a pipe" in third
    assert "error CS1002" in third and rig.ran == [cmd, "dotnet build  | head -3"]
    _edit(rig)
    assert rig.call("shell", cmd=cmd).startswith("exit code 0")  # an edit resets it
    assert len(rig.ran) == 3


def test_a_piped_build_that_succeeded_is_never_a_failure(tmp_path: Path) -> None:
    cmd = "dotnet build 2>&1 | tail -5"
    ok = "Build succeeded.\n    0 Warning(s)\n    0 Error(s)\n"
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out=ok))
    for i in range(3):
        assert rig.call("shell", cmd=cmd + f" # {i}").startswith("exit code 0")
    assert len(rig.ran) == 3 and rig.diag.guard["repeat"] == 0
    rig.call("shell", cmd=cmd + " # 0")  # the second identical result
    # an identical successful call is answered as a repeat, never as a failure
    assert "Same result" in rig.call("shell", cmd=cmd + " # 0")


def test_an_unpiped_exit_zero_is_never_read_as_a_failure_whatever_it_prints(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="Build FAILED. (a doc string)\n"))
    for i in range(3):
        assert rig.call("shell", cmd=f"cat build{i}.log").startswith("exit code 0")
        assert rig.call("shell", cmd=f"echo 'Build FAILED {i}'").startswith("exit code 0")
    assert rig.diag.guard["repeat"] == 0


def test_an_absent_toolchain_behind_a_pipe_closes_the_family(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out=ABSENT))  # tail's exit status
    rig.call("shell", cmd="cargo build 2>&1 | tail -5")
    _edit(rig)
    rig.call("shell", cmd="cargo test | head -20")
    closed = rig.call("shell", cmd="cargo check")
    assert "(command-not-found) at calls 1 and 3" in closed and len(rig.ran) == 2


def test_a_model_error_behind_a_pipe_never_closes_a_family(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out=CS1002 + "Build FAILED.\n"))
    for i in range(4):
        _edit(rig, i)
        assert rig.call("shell", cmd=f"dotnet build -v {i} | tail -3").startswith("exit code 0")
    assert rig.diag.guard["family"] == 0 and len(rig.ran) == 4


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
    one output prefix closed the family (a duration rule), and the build that would have passed
    after the fix was answered "does not run in this sandbox". CS1002 has no signature."""
    rig = make_rig(tmp_path, FILES, replies={
        "dotnet build": failing(secs=0.5, out=CS1002), "dotnet build -c Release": failing(
            secs=0.5, out=CS1002), "dotnet build -v q": Reply(rc=0, out="Build succeeded.\n")})
    rig.call("shell", cmd="dotnet build")
    rig.call("shell", cmd="dotnet build -c Release")
    _edit(rig)                                                          # the model's fix
    after = rig.call("shell", cmd="dotnet build -v q")
    assert after.startswith("exit code 0") and "does not run" not in after
    assert rig.ran == ["dotnet build", "dotnet build -c Release", "dotnet build -v q"]
    assert rig.diag.guard["family"] == 0 and rig.guard.closed_families() == {}
