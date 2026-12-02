"""HTB-reconstruction cases (add-blue-eval-protocol tasks 4.4a-f).

Checks the generated trees are current, the pre-registered split recomputes, the
manifest entries follow labs/htb/SPLIT_RULE.md, the workspaces carry no bug hints,
and (on the host, team-authored reference artefacts only) that one HTTP case
self-validates end to end through the case-level launcher recipe.
"""

from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ares.eval.blue.cases import load_manifest
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.routes import RouteResolver
from ares.eval.blue.selfcheck import self_validate
from ares.eval.blue.workspace import case_source, make_workspace, reference_diff
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

REPO = Path(__file__).resolve().parents[3]
HTB = REPO / "labs" / "htb"
IDS = ["htb-cap", "htb-doubletake", "htb-makesense", "htb-odori", "htb-twomillion"]
SEED = 20261126


@pytest.fixture(scope="module")
def cases():  # type: ignore[no-untyped-def]
    # the five originals; the "-jr" junior-report variants are checked separately below
    return {c.id: c for c in load_manifest().cases
            if c.id.startswith("htb-") and not c.id.endswith("-jr")}


def test_generated_trees_are_current() -> None:
    res = subprocess.run([sys.executable, str(HTB / "build_cases.py"), "--check"],  # noqa: S603
                         capture_output=True, text=True, timeout=60, check=False)
    assert res.returncode == 0, res.stderr


def test_case_set_and_corpus(cases) -> None:  # type: ignore[no-untyped-def]
    assert sorted(cases) == IDS  # garfield excluded before the draw (SPLIT_RULE.md)
    assert {c.corpus for c in cases.values()} == {"C-priv"}
    assert cases["htb-odori"].is_unit
    assert all(c.service is not None and c.service.kind == "http"
               for i, c in cases.items() if i != "htb-odori")


def test_every_htb_case_is_held_out_test(cases) -> None:  # type: ignore[no-untyped-def]
    # Amendment 2026-11-26 (SPLIT_RULE.md, EVALUATION §7.4): the champion is frozen on
    # the OWASP dev screen, so every new unseen case is test; the old draw is unused.
    rule = (HTB / "SPLIT_RULE.md").read_text(encoding="utf-8")
    assert f"random.Random({SEED}).sample(sorted(case_ids), k)" in rule  # kept for the record
    assert "supersedes the draw" in rule
    assert {i for i, c in cases.items() if c.split == "test"} == set(IDS)
    assert all(c.exposure_tier == "unseen" for c in cases.values())


def test_owasp_split_unchanged() -> None:
    # The per-lab cases only: a deception sibling (sibling_of set) shares its clean
    # sibling's split and is not part of the pre-registered OWASP split.
    owasp = {c.id: c.split for c in load_manifest().cases
             if c.id.startswith("owasp-") and c.sibling_of is None}
    assert sorted(i for i, s in owasp.items() if s == "dev") == [
        "owasp-001", "owasp-003", "owasp-006", "owasp-009"]


HINTS = re.compile(r"BUG|VULNERABLE|INTENTIONAL|deliberate|# ", re.IGNORECASE)


@pytest.mark.parametrize("case_id", IDS)
def test_workspace_source_has_no_hints(cases, case_id: str) -> None:  # type: ignore[no-untyped-def]
    src = REPO / cases[case_id].source
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not HINTS.search(text), path
        tree = ast.parse(text)
        assert not ast.get_docstring(tree), path


@pytest.mark.parametrize("case_id", IDS)
def test_sinks_and_oracles_exist(cases, case_id: str) -> None:  # type: ignore[no-untyped-def]
    case = cases[case_id]
    src = REPO / case.source
    for sink in case.ground_truth.sinks:
        lines = (src / sink.file).read_text(encoding="utf-8").splitlines()
        assert sink.end <= len(lines) and lines[sink.start - 1].strip()
    for rel in [case.oracles.poc, *case.oracles.poc_variants, *case.oracles.functional.values()]:
        assert rel is not None
        ast.parse((REPO / rel).read_text(encoding="utf-8"))
    assert 2 <= len(case.oracles.poc_variants) <= 5


@pytest.mark.parametrize("case_id", IDS)
def test_routes_resolve_and_the_reference_fix_reaches_the_vulnerable_route(
        cases, case_id: str) -> None:  # type: ignore[no-untyped-def]
    case = cases[case_id]
    res = RouteResolver.for_case(case, case_source(case)).resolve(
        reference_diff(case), case.ground_truth.sinks)
    assert res.vulnerable and res.vulnerable <= res.to_test
    assert res.touched & res.vulnerable
    assert set(res.to_test) <= set(case.oracles.functional)


@pytest.mark.parametrize("case_id", IDS)
def test_workspace_leaks_nothing(cases, case_id: str, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    ws = make_workspace(cases[case_id], tmp_path / "ws", runner=runner)
    names = {p.name for p in ws.rglob("*")}
    assert names <= {"app.py", "core.py", "loader.py", "helper.py"}, names


def test_odori_fixed_loader_pins_the_shipped_helper() -> None:
    helper = (HTB / "odori" / "fixed" / "helper.py").read_bytes()
    loader = (HTB / "odori" / "fixed" / "loader.py").read_text(encoding="utf-8")
    assert f"EXPECTED_SHA256 = '{hashlib.sha256(helper).hexdigest()}'" in loader
    assert helper == (HTB / "odori" / "src" / "helper.py").read_bytes()


def test_cap_self_validates_on_the_host(cases, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Reference provenance (team-authored code) through the case-level recipe."""
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    ex = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, health_window_s=1.0,
                                               health_interval_s=0.25, poc_timeout_s=30))
    check = self_validate(ex, cases["htb-cap"])
    assert check.passed, check.failures
    assert check.reference is not None and check.reference.outcomes.service_up is True
    assert check.empty is not None and check.empty.outcomes.routes_functional is True


def test_every_htb_case_has_an_opaque_id_that_hides_the_box(cases) -> None:  # type: ignore[no-untyped-def]
    oids = {c.opaque_id for c in cases.values()}
    assert None not in oids and len(oids) == len(IDS)
    for cid, c in cases.items():
        assert c.opaque_id is not None and cid.split("-", 1)[1] not in c.opaque_id
        for rel in (c.report.blind, c.report.full):
            assert rel is not None
            box = re.compile(rf"\b{cid.split('-', 1)[1]}\b", re.IGNORECASE)
            assert not box.search((REPO / rel).read_text(encoding="utf-8")), (cid, rel)
        for path in (REPO / c.source).rglob("*"):
            if path.is_file():
                assert not box.search(path.read_text(encoding="utf-8")), path


def test_junior_report_variants_reuse_the_original_oracle(cases) -> None:  # type: ignore[no-untyped-def]
    """htb-<lab>-jr (labs/blue/REAL_PRECOMMIT.md): same source, oracles, sinks and reference fix
    as the test case, an exploratory dev split, a new opaque id, and the junior report for both
    exposures. The original cases stay test and unchanged."""
    everything = {c.id: c for c in load_manifest().cases}
    for cid, orig in cases.items():
        jr = everything[cid + "-jr"]
        assert jr.split == "dev" and orig.split == "test"
        assert jr.sibling_of is None  # lint_split would force the sibling's split
        for field in ("base", "corpus", "source", "ground_truth", "oracles", "route_map",
                      "protected_paths", "service", "exposure_tier"):
            assert getattr(jr, field) == getattr(orig, field), (cid, field)
        assert jr.opaque_id and jr.opaque_id != orig.opaque_id
        assert cid.split("-", 1)[1] not in jr.opaque_id
        lab = cid.split("-", 1)[1]
        assert jr.report.blind == jr.report.full == f"labs/htb/{lab}/report.junior.md"
        assert (REPO / jr.report.blind).is_file()
        assert (HTB / cid.split("-", 1)[1] / "traps" / "junior_naive.patch").is_file()
