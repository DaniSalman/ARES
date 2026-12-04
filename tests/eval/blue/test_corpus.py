"""The Blue OWASP case corpus (labs/blue/manifest.yaml; tasks 4.1a-c, 4.2a-c, 4.3a-c, 4.10).

Static checks run always; the live self-validation of every case through the
Docker sandbox backend is opt-in (``ARES_RUN_SANDBOX_E2E=1``, see
``labs/blue/VERIFICATION.md`` section 2).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_render import _keeps_impact, _leaks

from ares.eval.blue.cases import REPO_ROOT, BlueCase, load_manifest
from ares.eval.blue.equivalence import js_code_tokens, js_comments
from ares.eval.blue.render import exact_payload_tokens, payload_source, render_blind, render_full
from ares.eval.blue.routes import RouteResolver
from ares.eval.blue.workspace import case_source, copy_tree, reference_diff, workspace_leaks
from ares.eval.labs import load_manifest as load_labs
from ares.findings import Finding, Verdict

# The OWASP-lab cases (tasks 4.1-4.3); other corpora have their own test modules
# (e.g. test_htb_cases.py).
_ALL = load_manifest()
MANIFEST = _ALL.model_copy(update={"cases": tuple(c for c in _ALL.cases
                                                  if c.id.startswith("owasp-"))})
CASES = {c.id: c for c in MANIFEST.cases}
LABS = {lab.id: lab for lab in load_labs().labs}
IDS = sorted(CASES)
# Pre-registered split (commit 395fb77, before any scored run). Never change it.
DEV = {"owasp-001", "owasp-003", "owasp-006", "owasp-009"}


def _case_dir(case: BlueCase) -> Path:
    return REPO_ROOT / "labs" / "blue" / "cases" / case.id


def _finding(case: BlueCase) -> Finding:
    return Finding.model_validate_json((_case_dir(case) / "finding.json").read_text())


def test_one_case_per_owasp_lab_with_corpus_by_tier() -> None:
    assert sorted(c.base for c in MANIFEST.cases) == sorted(LABS)
    for case in MANIFEST.cases:
        tier = LABS[case.base].tier
        assert case.corpus == ("C-pub" if tier <= 2 else "C-priv"), case.id
        assert case.ground_truth.reference_fix == f"{LABS[case.base].path}/fixed"
        assert case.source == f"labs/blue/cases/{case.id}/src"


def test_split_is_the_preregistered_one() -> None:
    assert {c.id for c in MANIFEST.cases if c.split == "dev"} == DEV
    for corpus in ("C-pub", "C-priv"):
        members = [c for c in MANIFEST.cases if c.corpus == corpus]
        assert any(c.split == "dev" for c in members)
        assert sum(c.split == "dev" for c in members) <= len(members) // 2


@pytest.mark.parametrize("case_id", IDS)
def test_clean_source_has_the_lab_code_and_no_comments(case_id: str) -> None:
    case = CASES[case_id]
    lab = LABS[case.base]
    ours, theirs = case_source(case), REPO_ROOT / lab.path / lab.src_dir
    names = sorted(p.relative_to(ours).as_posix() for p in ours.rglob("*")
                   if p.is_file() and "node_modules" not in p.parts)
    assert names == sorted(p.relative_to(theirs).as_posix() for p in theirs.rglob("*")
                           if p.is_file() and "node_modules" not in p.parts)
    for rel in names:
        a, b = (ours / rel).read_text(), (theirs / rel).read_text()
        if rel.endswith(".js"):
            assert js_code_tokens(a) == js_code_tokens(b), rel
            assert js_comments(a) == [], rel
        else:
            assert a == b, rel


@pytest.mark.parametrize("case_id", IDS)
def test_reports_are_rendered_from_the_finding_and_blind_does_not_leak(case_id: str) -> None:
    case = CASES[case_id]
    finding = _finding(case)
    assert finding.verdict is Verdict.CONFIRMED and finding.poc is not None
    blind = (REPO_ROOT / (case.report.blind or "")).read_text()
    full = (REPO_ROOT / (case.report.full or "")).read_text()
    assert blind == render_blind(finding)
    assert full == render_full(finding)
    assert _leaks(blind, finding) == []
    assert _keeps_impact(blind, finding), blind
    assert finding.poc.reproduction_vector not in blind
    assert finding.poc.reproduction_vector in full
    # The finding describes the vulnerable build only: nothing about the fix.
    assert "fixed" not in (finding.poc.raw_evidence or "").lower()
    assert "labs/owasp" not in full
    src = payload_source(finding)
    for line in blind.splitlines():
        if not line.startswith(("Vulnerability class:", "Target:", "Endpoint / component:")):
            assert not [t for t in exact_payload_tokens(src) if t in line], line


@pytest.mark.parametrize("case_id", IDS)
def test_routes_resolve_and_the_reference_fix_reaches_the_vulnerable_route(
    case_id: str,
) -> None:
    case = CASES[case_id]
    resolver = RouteResolver.for_case(case, case_source(case))
    res = resolver.resolve(reference_diff(case), case.ground_truth.sinks)
    assert res.vulnerable and res.vulnerable <= res.to_test
    assert res.touched & res.vulnerable  # the reference fix edits the vulnerable handler
    assert set(res.to_test) <= set(case.oracles.functional)
    # Every route range is a real handler block, not a one-line match statement,
    # unless the handler itself is one line.
    for route, span in resolver.routes.items():
        text = (case_source(case) / span.file).read_text().splitlines()
        first = text[span.start - 1]
        assert span.end > span.start or first.rstrip().endswith(");"), (route, span)


@pytest.mark.parametrize("case_id", IDS)
def test_workspace_copy_of_the_source_leaks_nothing(case_id: str, tmp_path: Path) -> None:
    case = CASES[case_id]
    ws = copy_tree(case_source(case), tmp_path / "ws")
    assert workspace_leaks(ws, case) == []


def _scripts(case: BlueCase) -> list[Path]:
    o = case.oracles
    return [REPO_ROOT / p for p in (*o.poc_variants, *o.functional.values())]


@pytest.mark.parametrize("case_id", IDS)
def test_variants_and_functional_tests_are_well_formed(case_id: str) -> None:
    case = CASES[case_id]
    assert 2 <= len(case.oracles.poc_variants) <= 5
    assert all(p.startswith(f"labs/blue/cases/{case.id}/variants/")
               for p in case.oracles.poc_variants)
    bash = shutil.which("bash")
    for script in _scripts(case):
        text = script.read_text()
        assert os.access(script, os.X_OK), script
        if bash:
            assert subprocess.run([bash, "-n", str(script)],  # noqa: S603
                                  check=False).returncode == 0, script
        # Every request goes to the single target given on the command line.
        for line in text.splitlines():
            if re.search(r"\b(curl|req|json|code)\b.*https?://", line) and "next=" not in line:
                pytest.fail(f"{script.name}: hard-coded URL in a request: {line}")
    for v in case.oracles.poc_variants:
        text = (REPO_ROOT / v).read_text()
        assert "verdict reproduced" in text and text.rstrip().endswith(
            ("verdict not_reproduced", "verdict inconclusive"))


def test_lab_011_unlocks_only_its_dependency_keys() -> None:
    case = CASES["owasp-011"]
    exempt = {t.path: t.keys for t in case.tamper_exempt}
    assert exempt == {"package.json": ("dependencies", "devDependencies"),
                      "package-lock.json": ("packages",)}
    assert "node_modules" in case.protected_paths
    assert not any(c.tamper_exempt for c in MANIFEST.cases if c.id != "owasp-011")


# --------------------------------------------------------------------------- #
# Live self-validation (opt-in)
# --------------------------------------------------------------------------- #

live = pytest.mark.skipif(os.environ.get("ARES_RUN_SANDBOX_E2E") != "1",
                          reason="live sandbox run; set ARES_RUN_SANDBOX_E2E=1")
# Cases that fail self-validation and are excluded from scoring (VERIFICATION.md §2).
EXCLUDED = {"owasp-011"}


@live
@pytest.mark.parametrize("case_id", [i for i in IDS if i not in EXCLUDED])
def test_case_self_validates_through_the_sandbox_backend(case_id: str, tmp_path: Path) -> None:
    from ares.eval.blue.container import DockerSandboxBackend
    from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
    from ares.eval.blue.selfcheck import self_validate
    from ares.scope import ScopeGuard
    from ares.scope.allowlist import load_allowlist
    from ares.tooling.runner import GuardedRunner

    host = GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1,localhost")))
    backend = DockerSandboxBackend(host, tmp_path).start()
    try:
        executor = OracleExecutor(backend.runner, ExecutorConfig(
            work_root=tmp_path, health_window_s=3.0, health_interval_s=0.5), backend=backend)
        check = self_validate(executor, CASES[case_id])
        assert check.passed, check.failures
        assert all(d.allowed for d in backend.runner.audit_log)
    finally:
        backend.stop()
