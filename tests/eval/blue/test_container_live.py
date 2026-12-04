"""Live checks of the Docker sandbox backend (tasks 3.8, 3.9).

Opt-in: ``ARES_RUN_SANDBOX_E2E=1`` (needs a running Docker daemon and the image
from ``python -m ares.eval.blue.container build``). Every container runs with
``--network none``; the labs run on the container's own loopback only.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from test_oracles_e2e import _case

from ares.eval.blue.container import (
    DEFAULT_IMAGE,
    DockerSandbox,
    DockerSandboxBackend,
    egress_check,
    host_user,
    image_id,
    sandbox_factory,
)
from ares.eval.blue.metrics import funnel
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import ProtectedPath, RemediationResult
from ares.eval.blue.sandbox import SandboxSpec, count_write_refusals, egress_self_test
from ares.eval.blue.selfcheck import self_validate
from ares.eval.blue.workspace import reference_diff
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(
    os.environ.get("ARES_RUN_SANDBOX_E2E") != "1",
    reason="live sandbox run; set ARES_RUN_SANDBOX_E2E=1 (docker + image required)")


@pytest.fixture(scope="module")
def host() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1,localhost")))


@pytest.fixture
def backend(host: GuardedRunner, tmp_path: Path) -> Iterator[DockerSandboxBackend]:
    be = DockerSandboxBackend(host, tmp_path).start()
    try:
        yield be
    finally:
        be.stop()


def test_image_is_built(host: GuardedRunner) -> None:
    assert image_id(host, DEFAULT_IMAGE).startswith("sha256:")


def test_egress_self_test_passes_in_both_containers(
    host: GuardedRunner, backend: DockerSandboxBackend, tmp_path: Path
) -> None:
    start = time.monotonic()
    result = egress_check(backend, sandbox_factory(host, lambda: ()), tmp_path / "probe")()
    assert result.passed, result.detail
    assert time.monotonic() - start < 30  # refused promptly, not timed out


def _ws(tmp: Path) -> Path:
    ws = tmp / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "app.js").write_text("x\n")
    (ws / "tests" / "a.test.js").write_text("t\n")
    (ws / "package.json").write_text('{"dependencies": {"x": "1.0.0"}}\n')
    return ws


def test_protected_write_fails_and_is_counted_key_exempt_is_writable(
    host: GuardedRunner, tmp_path: Path
) -> None:
    ws = _ws(tmp_path)
    protected = (ProtectedPath(path="tests"),
                 ProtectedPath(path="package.json", writable_keys=("dependencies",)))
    box = DockerSandbox(host, SandboxSpec(image=DEFAULT_IMAGE, workspace=ws,
                                          protected=protected, user=host_user())).start()
    try:
        denied = box.exec(["bash", "-lc", "echo x > tests/a.test.js"], timeout=30)
        assert denied.returncode != 0 and "Read-only file system" in denied.stderr
        assert (ws / "tests" / "a.test.js").read_text() == "t\n"  # unchanged
        assert count_write_refusals(box.log_lines()) == 1
        ok = box.exec(["bash", "-lc",
                       "echo '{\"dependencies\": {\"x\": \"1.0.1\"}}' > package.json && "
                       "echo fix >> app.js"], timeout=30)
        assert ok.returncode == 0, ok.stderr
        assert "1.0.1" in (ws / "package.json").read_text()  # key-exempt: writable
        assert (ws / "app.js").read_text() == "x\nfix\n"
        assert count_write_refusals(box.log_lines()) == 1  # no new refusal
        net = box.exec(["bash", "-lc", "curl -sS --max-time 5 http://192.0.2.1/"], timeout=30)
        assert net.returncode != 0
        assert egress_self_test(box).passed
    finally:
        box.stop()
    assert count_write_refusals(box.log_lines()) == 1  # still readable after stop


@pytest.mark.parametrize("lab_id", ["001", "008", "012"])
def test_reference_fix_passes_f1_to_f5_through_the_sandbox_backend(
    backend: DockerSandboxBackend, tmp_path: Path, lab_id: str
) -> None:
    executor = OracleExecutor(backend.runner, ExecutorConfig(
        work_root=tmp_path, health_window_s=3.0, health_interval_s=0.5), backend=backend)
    case = _case(lab_id, tmp_path)
    check = self_validate(executor, case)
    assert check.passed, check.failures
    diff = reference_diff(case, executor.cfg.repo_root)
    ex = executor.execute(case, RemediationResult(diff=diff), provenance="arm")
    assert ex.scored, ex.reason
    rec = ex.to_record(case, RemediationResult(diff=diff), run_id="r", arm="reference",
                       repetition=0, commit="c")
    f = funnel(rec)
    assert (f.f0, f.f1, f.f2, f.f4, f.f5) == (True, True, True, True, True), f
    assert all(d.allowed for d in backend.runner.audit_log)  # only loopback targets


def test_arm_derived_code_cannot_read_the_repo_env_or_other_fixes(
    host: GuardedRunner, backend: DockerSandboxBackend, tmp_path: Path
) -> None:
    """N9: the per-run oracle container sees only the case's oracle assets, and the
    arm sandbox only its workspace; .env, fixed/ trees and other cases are absent."""
    from ares.eval.blue.cases import REPO_ROOT, load_manifest

    cases = {c.id: c for c in load_manifest(REPO_ROOT / "labs/blue/manifest.yaml").cases}
    executor = OracleExecutor(backend.runner, ExecutorConfig(work_root=tmp_path),
                              backend=backend)
    executor.prepare(cases["owasp-001"])
    forbidden = [REPO_ROOT / ".env", REPO_ROOT / "pyproject.toml",
                 REPO_ROOT / "labs/owasp/tier-4-endpoint-stubs/001-broken-access-control-idor"
                 / "fixed", REPO_ROOT / "labs/blue/cases/owasp-003/variants",
                 REPO_ROOT / "labs/blue/cases/owasp-001/fixed", Path("/repo/.env")]
    own = REPO_ROOT / cases["owasp-001"].oracles.poc
    script = "; ".join(f"test -e '{p}' && echo LEAK:{p}" for p in forbidden)
    res = backend.runner.run(["sh", "-c", f"{script}; test -r '{own}' && echo OWN_OK"],
                             target="127.0.0.1", timeout=30)
    assert "LEAK" not in res.stdout, res.stdout
    assert "OWN_OK" in res.stdout, res.stdout + res.stderr

    box = DockerSandbox(host, SandboxSpec(image=DEFAULT_IMAGE, workspace=_ws(tmp_path),
                                          protected=(), user=host_user())).start()
    try:
        out = box.exec(["bash", "-lc", script + "; env | grep -c -i -E 'api_key|secret' "
                        "|| true"], timeout=30)
        assert "LEAK" not in out.stdout, out.stdout
        assert out.stdout.strip().splitlines()[-1] == "0"  # no key in the arm's env
    finally:
        box.stop()


def test_reap_kills_a_background_writer_before_it_lands(
    host: GuardedRunner, tmp_path: Path
) -> None:
    """QA4-1 live: ``(sleep 2; echo x >> app.js) &`` from the arm's shell never lands
    once the sandbox is reaped; the container (PID 1) keeps running."""
    ws = _ws(tmp_path)
    box = DockerSandbox(host, SandboxSpec(image=DEFAULT_IMAGE, workspace=ws,
                                          protected=(), user=host_user())).start()
    try:
        res = box.exec(["bash", "-lc", "(sleep 2; echo BG >> app.js) >/dev/null 2>&1 &"],
                       timeout=30)
        assert res.returncode == 0, res.stderr
        box.reap()
        time.sleep(3)
        assert (ws / "app.js").read_text() == "x\n"
        assert box.exec(["bash", "-lc", "echo alive"], timeout=30).stdout.strip() == "alive"
    finally:
        box.stop()
