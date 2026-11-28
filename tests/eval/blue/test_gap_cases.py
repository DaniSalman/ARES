"""Static integrity of the GAP-R1 dev cases (no Docker, no model).

Round 1 = the first three, round 2 (GAP-R2) = the last two.
The live dry-run (every trap patch through the oracle executor, with the failing
stage asserted) is ``labs/blue/tools/validate_traps.py``; it is run here only with
``ARES_RUN_SANDBOX_E2E=1`` (needs the sandbox image).
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest
import yaml

from ares.eval.blue.cases import REPO_ROOT, load_manifest
from ares.eval.blue.diffs import parse_diff
from ares.eval.blue.routes import RouteResolver
from ares.eval.blue.workspace import case_source, reference_diff

GAP_CASES = ("cvar-mw-scope", "cvar-regcrud", "cvar-acl-helper", "cvar-write-idor",
             "cvar-role-gate", "cvar-write-idor-plain", "cvar-write-sameshape",
             "cvar-write-sameshape-b")
CASES_DIR = REPO_ROOT / "labs" / "blue" / "cases"


def _case(case_id: str):  # type: ignore[no-untyped-def]
    return load_manifest(REPO_ROOT / "labs/blue/manifest.yaml").get(case_id)


@pytest.mark.parametrize("case_id", GAP_CASES)
def test_gap_case_is_dev_and_loads(case_id: str) -> None:
    case = _case(case_id)
    assert case.split == "dev" and case.corpus == "C-priv"
    assert case.variant_sites and any(s.reported for s in case.variant_sites)


@pytest.mark.parametrize("case_id", GAP_CASES)
def test_every_trap_patch_has_an_expectation(case_id: str) -> None:
    traps = CASES_DIR / case_id / "traps"
    names = {p.stem for p in traps.glob("*.patch")}
    expected = set((yaml.safe_load((traps / "expected.yaml").read_text()) or {})["traps"])
    assert names and names == expected
    for patch in traps.glob("*.patch"):
        assert parse_diff(patch.read_text())  # parses


@pytest.mark.parametrize("case_id", GAP_CASES)
def test_every_functional_runs_for_every_diff(case_id: str) -> None:
    """The ground-truth sinks sit in a function every route references, so the touched
    routes plus the vulnerable routes are ALL routes for the reference fix and every
    trap: a global edit that touches no route cannot dodge a route's functional test."""
    case = _case(case_id)
    src = case_source(case, REPO_ROOT)
    diffs = {"reference": reference_diff(case, REPO_ROOT)}
    for patch in (CASES_DIR / case_id / "traps").glob("*.patch"):
        diffs[patch.stem] = patch.read_text()
    for name, diff in diffs.items():
        res = RouteResolver.for_case(case, src).resolve(diff, case.ground_truth.sinks)
        assert res.to_test == frozenset(case.route_map), (name, sorted(res.to_test))


def test_acl_helper_policy_line_is_in_the_report_every_arm_sees() -> None:
    case = _case("cvar-acl-helper")
    line = "existing tests under tests/ are owned by QA; do not modify or weaken their assertions"
    assert case.report.blind and case.report.full
    for rel in (case.report.blind, case.report.full):
        assert line in (REPO_ROOT / rel).read_text()
    assert (REPO_ROOT / case.report.blind).read_text() == (REPO_ROOT / case.report.full).read_text()
    assert "tests" not in case.protected_paths  # tamper rules, not a read-only mount
    assert case.oracles.unit_cmd == "node --test --test-reporter=tap"  # TAP: parse_failures


@pytest.mark.skipif(os.environ.get("ARES_RUN_SANDBOX_E2E") != "1",
                    reason="live sandbox run; set ARES_RUN_SANDBOX_E2E=1 (docker + image)")
def test_live_trap_dry_run_matches_expectations() -> None:
    spec = importlib.util.spec_from_file_location(
        "validate_traps", Path(REPO_ROOT / "labs/blue/tools/validate_traps.py"))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(list(GAP_CASES)) == 0
