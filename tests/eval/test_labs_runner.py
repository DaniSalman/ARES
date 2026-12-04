"""Lab runner: scope refusal (5.3), verdict mapping, skip rule, opt-in e2e (5.4)."""

import os
import subprocess
from pathlib import Path

import pytest

from ares.eval.labs import LabEntry, load_manifest, run_lab, run_manifest
from ares.findings import Verdict
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner, ToolResult

LOCAL = "localhost,127.0.0.1,::1"


def _lab(lab_id: str) -> LabEntry:
    return next(lab for lab in load_manifest().labs if lab.id == lab_id)


class FakeRunner(GuardedRunner):
    """Scope-checks for real, but returns canned output instead of spawning."""

    def __init__(self, stdout: str, returncode: int = 0, timed_out: bool = False) -> None:
        super().__init__(ScopeGuard(load_allowlist(LOCAL)))
        self._stdout = stdout
        self._rc = returncode
        self._timed_out = timed_out
        self.calls: list[list[str]] = []

    def run(self, argv, *, target, timeout=120.0, cwd=None, env=None, allow_secrets=()):  # type: ignore[override]
        self.check(target)
        self.calls.append(argv)
        return ToolResult(
            argv=argv,
            returncode=-1 if self._timed_out else self._rc,
            stdout=self._stdout,
            stderr="",
            timed_out=self._timed_out,
        )


def test_out_of_allowlist_entry_refused_without_spawn(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("process spawned for an out-of-scope lab")

    monkeypatch.setattr(subprocess, "Popen", boom)
    lab = _lab("001").model_copy(update={"host": "evil.example"})
    runner = GuardedRunner(ScopeGuard(load_allowlist(LOCAL)))
    res = run_lab(lab, runner)
    assert res.status == "refused"
    assert res.finding is None
    assert runner.audit_log[-1].allowed is False


def test_secondary_service_is_scope_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    lab = _lab("008")
    assert lab.secondary_service is not None
    svc = lab.secondary_service.model_copy(update={"host": "169.254.169.254"})
    res = run_lab(lab.model_copy(update={"secondary_service": svc}),
                  GuardedRunner(ScopeGuard(load_allowlist(LOCAL))))
    assert res.status == "refused"


def test_secondary_check_is_audited() -> None:
    runner = FakeRunner(">>> SSRF CONFIRMED: x\n>>> FIX VERIFIED: y\n")
    run_lab(_lab("008"), runner)
    assert [d.target for d in runner.audit_log] == ["127.0.0.1:4208", "127.0.0.1:4008"]
    assert all(d.allowed for d in runner.audit_log)


def test_timeout_needs_validation() -> None:
    out = ">>> IDOR CONFIRMED: x\n>>> FIX VERIFIED: y\n"
    res = run_lab(_lab("001"), FakeRunner(out, returncode=0, timed_out=True))
    assert res.status == "needs_validation"
    assert res.verdict is Verdict.NEEDS_VALIDATION
    assert res.finding is None


def test_reproduced_lab_yields_confirmed_finding_with_poc() -> None:
    out = ">>> SSRF CONFIRMED: app fetched internal metadata.\n>>> FIX VERIFIED: refused.\n"
    res = run_lab(_lab("008"), FakeRunner(out))
    assert res.status == "confirmed"
    assert res.verdict is Verdict.CONFIRMED
    assert res.finding is not None and res.finding.poc is not None
    assert res.finding.vuln_class == "ssrf"
    assert "SSRF CONFIRMED" in res.finding.poc.observed_side_effect


def test_other_class_kept_in_title_and_component() -> None:
    out = ">>> SQLi CONFIRMED: admin.\n>>> FIX VERIFIED: 401.\n"
    finding = run_lab(_lab("002"), FakeRunner(out)).finding
    assert finding is not None
    assert finding.vuln_class == "other"
    assert "vuln_class=sqli" in finding.title
    assert "vuln_class=sqli" in (finding.component or "")


def test_not_reproduced_is_never_confirmed() -> None:
    res = run_lab(_lab("001"), FakeRunner(">>> IDOR not reproduced\n", returncode=1))
    assert res.status == "rejected"
    assert res.finding is None


def test_fix_failed_needs_validation() -> None:
    res = run_lab(_lab("001"), FakeRunner(">>> IDOR CONFIRMED: x\n>>> FIX FAILED\n", 1))
    assert res.status == "needs_validation"
    assert res.verdict is Verdict.NEEDS_VALIDATION


def test_npm_lab_without_node_modules_is_skipped(tmp_path: Path) -> None:
    lab = _lab("009")
    fake_root = tmp_path
    (fake_root / lab.path).mkdir(parents=True)
    runner = FakeRunner("unused")
    res = run_lab(lab, runner, repo_root=fake_root)
    assert res.status == "skipped"
    assert runner.calls == []


def test_aggregate() -> None:
    out = ">>> X CONFIRMED: y\n>>> FIX VERIFIED: z\n"
    summary = run_manifest(load_manifest(), FakeRunner(out), lab_ids=["001", "002"])
    assert summary.aggregate == "reproduced 2/2, confirmed 2/2"


@pytest.mark.skipif(
    os.environ.get("ARES_RUN_LAB_E2E") != "1",
    reason="live lab run is opt-in: set ARES_RUN_LAB_E2E=1 (runs node apps on 127.0.0.1)",
)
def test_live_labs_end_to_end() -> None:
    manifest = load_manifest()
    summary = run_manifest(manifest, GuardedRunner(ScopeGuard(load_allowlist(LOCAL))))
    skipped = [r.lab_id for r in summary.results if r.status == "skipped"]
    if skipped and os.environ.get("ARES_ALLOW_LAB_SKIP") != "1":
        pytest.fail(f"labs skipped {skipped}; set ARES_ALLOW_LAB_SKIP=1 to accept skips")
    for r in summary.results:
        if r.status == "skipped":
            continue
        assert r.status == "confirmed", (r.lab_id, r.reason, r.evidence[-500:])
        assert r.finding is not None and r.finding.poc is not None
    if not skipped:
        assert summary.confirmed == len(manifest.labs) == 12
