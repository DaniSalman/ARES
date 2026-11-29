"""Guard QA round 2 (2026-11-29): an application's own output must never close a toolchain.

The family rule closes a toolchain on an environment SIGNATURE in the output. Two signatures
(a read-only file system, no network) are also what an APPLICATION prints when its own code or
test writes under the read-only root or resolves a host name. For a package or build manager
(``dotnet``, ``npm``, ``mvn``) such text is the toolchain's; for a script or test runner
(``pytest``, ``node``, ``php``, ``java``) it is the application's, and closing the runner for good
refused every later call, a syntax check included. Also: a read-only command that merely PRINTS
failure words (``grep x log | head``) is not a failed call, Node's ``EROFS`` is a read-only file
system, and ``dotnet test``'s own summary line is a failure behind a pipe."""

from __future__ import annotations

from pathlib import Path

import pytest
from v2fakes import Reply, failing, make_rig

from ares.blue.tools.guard import env_signature, output_reports_failure

FILES = {"App.sln": "", "app.py": "x = 1\n"}
ROFS = "OSError: [Errno 30] Read-only file system: '/app/data'\n"
ENOTFOUND = "Error: getaddrinfo ENOTFOUND evil.example\n    at GetAddrInfoReqWrap.onlookupall\n"


def _edit(rig, i: int = 0) -> None:  # type: ignore[no-untyped-def]
    rig.call("edit", path="app.py", old=f"x = {i + 1}", new=f"x = {i + 2}")


@pytest.mark.parametrize("runner", ["pytest", "node", "php", "java"])
def test_a_network_error_printed_by_the_application_never_closes_a_runner(
        tmp_path: Path, runner: str) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(out=ENOTFOUND))
    for i in range(4):
        out = rig.call("shell", cmd=f"{runner} check{i}")
        assert out.startswith("exit code 1") and "[ARES guard]" not in out
    assert len(rig.ran) == 4 and rig.guard.closed_signatures() == {}
    assert env_signature(runner, f"{runner} x", 1, ENOTFOUND) is None


@pytest.mark.parametrize("manager", ["dotnet", "npm", "go", "pip"])
def test_the_same_text_from_a_package_manager_still_closes_it(
        tmp_path: Path, manager: str) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(out=ENOTFOUND))
    rig.call("shell", cmd=f"{manager} one")
    rig.call("shell", cmd=f"{manager} two")
    assert rig.guard.closed_signatures() == {manager: "no-network"}
    assert "[ARES guard]" in rig.call("shell", cmd=f"{manager} three")


def test_an_application_write_to_the_read_only_root_closes_a_runner_only_until_an_edit(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(out=ROFS))
    rig.call("shell", cmd="pytest tests/test_a.py")
    rig.call("shell", cmd="pytest tests/test_b.py")
    assert rig.guard.closed_signatures() == {"pytest": "read-only-filesystem"}
    assert "[ARES guard] `pytest` failed" in rig.call("shell", cmd="pytest tests/test_c.py")
    _edit(rig)  # the application may write somewhere else now
    assert rig.call("shell", cmd="pytest tests/test_c.py").startswith("exit code 1")
    assert rig.ran[-1] == "pytest tests/test_c.py"  # it ran (once), it was not answered


def test_a_build_manager_on_a_read_only_root_stays_closed_across_edits(tmp_path: Path) -> None:
    """Maven's local repository on the read-only root (jdk17 image) is the toolchain's."""
    rig = make_rig(tmp_path, FILES, default=failing(out=ROFS))
    rig.call("shell", cmd="mvn -o test")
    rig.call("shell", cmd="mvn -o package")
    _edit(rig)
    assert "[ARES guard] `mvn` failed" in rig.call("shell", cmd="mvn -o verify")


@pytest.mark.parametrize("runner", ["pytest", "node", "php", "java"])
def test_an_absent_runner_stays_closed_across_edits(tmp_path: Path, runner: str) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(
        out=f"bash: line 1: {runner}: command not found\n", rc=127))
    rig.call("shell", cmd=f"{runner} a")
    rig.call("shell", cmd=f"{runner} b")
    _edit(rig)
    assert f"[ARES guard] `{runner}` failed" in rig.call("shell", cmd=f"{runner} c")


def test_nodes_erofs_is_a_read_only_file_system() -> None:
    body = "npm ERR! code EROFS\nnpm ERR! EROFS: read-only file system, mkdir '/root/.npm'\n"
    sig = env_signature("npm", "npm install", 1, body)
    assert sig is not None and sig.name == "read-only-filesystem"
    assert env_signature("npm", "npm test", 1, "AssertionError: erosion rate\n") is None


def test_a_read_only_command_that_prints_failure_words_is_not_a_failed_call(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(
        rc=0, out="build.log:3:error CS1002: ; expected\nBuild FAILED.\n"))
    for i in range(3):  # different commands: only whether the words make a FAILED call is tested
        assert rig.call("shell", cmd=f"grep -n error build{i}.log | head -5").startswith(
            "exit code 0")
        assert rig.call("shell", cmd=f"cat build{i}.log | tail -20").startswith("exit code 0")
    assert len(rig.ran) == 6 and rig.diag.guard["repeat"] == 0
    # the same words from a call that BUILDS are still a failure behind the pipe
    rig.call("shell", cmd="dotnet build 2>&1 | tail -5")
    rig.call("shell", cmd="dotnet build 2>&1 | tail -5")  # identical output: the repeat is counted
    assert "Same failure" in rig.call("shell", cmd="dotnet build 2>&1 | tail -5")


def test_dotnet_tests_failing_behind_a_pipe_are_a_failure_and_a_green_run_is_not() -> None:
    red = "Failed!  - Failed:     6, Passed:  1541, Skipped:     2, Total:  1549, Duration: 6 s\n"
    green = "Passed!  - Failed:     0, Passed:  1547, Skipped:     2, Total:  1549, Duration: 6 s\n"
    assert output_reports_failure(red) and not output_reports_failure(green)
    assert not output_reports_failure("Failed!  - Failed:     0, Passed:  3, Total: 3\n")


def test_a_model_caused_failure_never_closes_anything_whatever_the_toolchain(
        tmp_path: Path) -> None:
    out = ("Failed!  - Failed:     6, Passed:  1541, Total:  1549\n"
           "  Failed Tests.CheckPermission [4 ms]\n  Error Message:\n   Assert.True() Failure\n")
    rig = make_rig(tmp_path, FILES, default=failing(out=out))
    for i in range(5):
        rig.call("shell", cmd=f"dotnet test --filter t{i}")
    assert len(rig.ran) == 5 and rig.guard.closed_signatures() == {}


# --- a build manager asked to RUN the application ---------------------------------------------

SOCKET = ("  Failed Tests.CallsPartner [31 ms]\n  Error Message:\n"
          "   System.Net.Http.HttpRequestException : Name or service not known "
          "(partner.example:443)\n")


@pytest.mark.parametrize("cmd", ["dotnet test", "dotnet run", "npm test", "npm run test:unit",
                                 "yarn test", "mvn test", "cargo run", "make check",
                                 "dotnet test --filter X | tail -20"])
def test_a_host_lookup_printed_by_the_applications_own_test_never_closes_the_family(
        tmp_path: Path, cmd: str) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(out=SOCKET))
    for i in range(3):  # a different argument each time: only the family rule is in play
        rig.call("shell", cmd=cmd.replace("X", f"t{i}") + (f" a{i}" if "|" not in cmd else ""))
    assert rig.guard.closed_signatures() == {}, cmd
    assert len(rig.ran) == 3


@pytest.mark.parametrize("cmd", ["dotnet restore", "dotnet build", "npm install", "npm ci",
                                 "mvn package -DskipTests"])
def test_the_same_text_from_a_restore_or_a_build_still_closes_the_family(
        tmp_path: Path, cmd: str) -> None:
    rig = make_rig(tmp_path, FILES, default=failing(out=SOCKET))
    rig.call("shell", cmd=cmd)
    rig.call("shell", cmd=cmd + " -v")
    assert list(rig.guard.closed_signatures().values()) == ["no-network"], cmd


def test_the_explicit_nuget_codes_close_dotnet_whatever_it_was_asked_to_do(
        tmp_path: Path) -> None:
    nu = "/w/A.csproj : error NU1301: Unable to load the service index for source\n"
    rig = make_rig(tmp_path, FILES, default=failing(out=nu))
    rig.call("shell", cmd="dotnet test")
    rig.call("shell", cmd="dotnet test --no-build")
    assert rig.guard.closed_signatures() == {"dotnet": "NU1301"}


def test_javas_unknown_host_exception_is_a_network_failure_of_the_build() -> None:
    body = "[ERROR] java.net.UnknownHostException: repo.maven.apache.org\n"
    sig = env_signature("mvn", "mvn -o package", 1, body)
    assert sig is not None and sig.name == "no-network"
    assert env_signature("mvn", "mvn test", 1, body) is None  # printed by a test
