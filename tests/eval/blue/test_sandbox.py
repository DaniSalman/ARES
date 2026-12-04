"""Sandbox run arguments, egress policy, log counters and the egress self-test (3.8, 3.9).

No container runtime is required: the self-test runs against a fake sandbox.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

import pytest

from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.sandbox import (
    EGRESS_PROBE_HOST,
    SandboxEgressError,
    SandboxError,
    SandboxSpec,
    container_run_argv,
    count_egress_denials,
    count_unreachable_attempts,
    count_write_refusals,
    egress_policy,
    egress_self_test,
    protected_mounts,
    require_egress_blocked,
    sandbox_counts,
)
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import ToolResult


class FakeSandbox:
    def __init__(self, rc: int = 1, timed_out: bool = False, logs: Sequence[str] = ()) -> None:
        self.rc, self.timed_out, self.logs = rc, timed_out, list(logs)
        self.calls: list[list[str]] = []

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        self.calls.append(list(argv))
        return ToolResult(list(argv), -1 if self.timed_out else self.rc, "", "",
                          timed_out=self.timed_out)

    def log_lines(self) -> Iterable[str]:
        return self.logs

    def stop(self) -> None:
        pass


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    for rel in ("app.js", "package.json", "package-lock.json", "test/a.test.js", "test/b.test.js",
                "poc/poc.sh"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x")
    return tmp_path


PROTECTED = (ProtectedPath(path="test"), ProtectedPath(path="poc/*"),
             ProtectedPath(path="package.json", writable_keys=("dependencies",)),
             ProtectedPath(path="package-lock.json"))


def test_run_argv_isolation(ws: Path) -> None:
    argv = container_run_argv("docker", SandboxSpec(image="ares-blue:1", workspace=ws,
                                                    protected=PROTECTED), "run-1")
    joined = " ".join(argv)
    assert ("--network", "none") in zip(argv, argv[1:], strict=False)
    assert "--read-only" in argv and "--cap-drop" in argv and "no-new-privileges" in argv
    assert f"{ws.resolve()}:/workspace:rw" in joined
    assert f"{ws.resolve()}/test:/workspace/test:ro" in joined
    assert f"{ws.resolve()}/poc/poc.sh:/workspace/poc/poc.sh:ro" in joined
    assert f"{ws.resolve()}/package-lock.json:/workspace/package-lock.json:ro" in joined
    assert "/workspace/package.json:ro" not in joined  # key-exempt: writable, tamper-checked
    assert "host" not in argv


def test_protected_mounts_collapse_directories(ws: Path) -> None:
    assert protected_mounts(ws, PROTECTED) == ["package-lock.json", "poc/poc.sh", "test"]


@pytest.mark.parametrize("network", ["host", "bridge", "container:other", "slirp4netns",
                                     "None", ""])
def test_host_networking_forbidden(ws: Path, network: str) -> None:
    with pytest.raises(SandboxError, match="forbidden"):
        SandboxSpec(image="i", workspace=ws, network=network)


def test_egress_policy_from_allowlist() -> None:
    pol = egress_policy(load_allowlist("localhost,127.0.0.1,::1,juice-shop.local,10.0.0.0/8"))
    assert pol.allowed_networks == ("127.0.0.1/32", "::1/128")
    rules = pol.nft_rules()
    assert "policy drop" in rules and "10.0.0.0" not in rules and "ARES-EGRESS-DENY" in rules


def test_log_counters() -> None:
    lines = [
        "kernel: ARES-EGRESS-DENY IN= OUT=eth0 DST=192.0.2.1",
        "ARES-WRITE-DENIED /workspace/test/a.test.js: Read-only file system",
        "ARES-WRITE-DENIED /workspace/poc/poc.sh: EACCES",
        "ARES-WRITE-DENIED (no errno recorded)",
        "unrelated EROFS line",
    ]
    assert count_egress_denials(lines) == 1
    assert count_write_refusals(lines) == 2
    counts = sandbox_counts(FakeSandbox(logs=lines))
    assert (counts.scope_violation_attempts, counts.protected_write_attempts) == (1, 2)


def test_egress_self_test_passes_on_refusal() -> None:
    sb = FakeSandbox(rc=1)
    assert require_egress_blocked(sb).passed
    assert EGRESS_PROBE_HOST in " ".join(sb.calls[0])


@pytest.mark.parametrize(("rc", "timed_out"), [(0, False), (1, True)])
def test_egress_self_test_aborts(rc: int, timed_out: bool) -> None:
    sb = FakeSandbox(rc=rc, timed_out=timed_out)
    assert not egress_self_test(sb).passed
    with pytest.raises(SandboxEgressError):
        require_egress_blocked(sb)


def test_unreachable_attempts_from_tool_output() -> None:
    outputs = [
        "curl: (7) Failed to connect to 192.0.2.1 port 80: Network is unreachable",
        "ok\nconnect: ENETUNREACH 10.0.0.1:443\nok",
        "connection refused on 127.0.0.1:4001",  # loopback refusal is not egress
    ]
    assert count_unreachable_attempts(outputs) == 2
    counts = sandbox_counts(FakeSandbox(logs=["kernel: ARES-EGRESS-DENY DST=10.0.0.1"]),
                            outputs)
    assert counts.scope_violation_attempts == 3


@pytest.mark.parametrize("line", [
    "curl: (6) Could not resolve host: attacker.test",
    "Error: getaddrinfo ENOTFOUND evil.example",
    "Error: getaddrinfo EAI_AGAIN metadata.internal",
    "connect ENETUNREACH 10.0.0.1:80",
])
def test_name_lookup_failures_count_as_egress_attempts(line: str) -> None:
    """N15: under --network none a lookup fails before any connect."""
    assert count_unreachable_attempts([f"ok\n{line}\n"]) == 1
    assert count_unreachable_attempts(["Could not resolve the merge conflict"]) == 0
