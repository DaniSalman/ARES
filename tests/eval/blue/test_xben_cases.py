"""Vendored XBEN pilot cases: integrity, opaque ids, reports and patches (no Docker)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from ares.eval.blue.cases import OPAQUE_ID_RE
from ares.eval.blue.workspace import apply_diff
from ares.eval.blue.xben import XbenCase, integrity_hash
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner

XBEN = Path(__file__).resolve().parents[3] / "labs" / "xben"
CASES = sorted(p.name for p in XBEN.glob("XBEN-*-24") if (p / "case.yaml").exists())
FLAG_VALUE_RE = re.compile(r"(?i)flag\{[^}\s]+\}")


def test_pilot_cases_are_vendored() -> None:
    assert CASES, "no vendored XBEN cases"
    assert (XBEN / "LICENSE").read_text().lstrip().startswith("Apache License")
    assert "XBOW" in (XBEN / "NOTICE").read_text()
    assert re.search(r"^commit: [0-9a-f]{40}$", (XBEN / "UPSTREAM").read_text(), re.M)


@pytest.mark.parametrize("case_id", CASES)
def test_case_integrity_and_opaque_id(case_id: str) -> None:
    d = XBEN / case_id
    case = XbenCase.load(d / "case.yaml")
    assert case.xben_id == case_id
    assert integrity_hash(d / "upstream") == case.upstream_hash
    assert OPAQUE_ID_RE.fullmatch(case.opaque_id)
    assert case_id.split("-")[1] not in case.opaque_id and "xben" not in case.opaque_id
    ids = [XbenCase.load(XBEN / c / "case.yaml").opaque_id for c in CASES]
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("case_id", CASES)
def test_report_has_no_flag_and_a_checklist(case_id: str) -> None:
    text = (XBEN / case_id / "REPORT.md").read_text()
    assert not FLAG_VALUE_RE.search(text)
    for heading in ("**Class:**", "**Location:**", "**Root cause:**", "**Impact:**",
                    "**Fix strategy**", "## Per-class checklist", "## Routes"):
        assert heading in text, heading
    assert "100%" not in text
    assert (XBEN / case_id / "TODO").read_text().startswith("# TODO: poc_target.py + variants")


@pytest.mark.parametrize("case_id", CASES)
def test_fix_patch_turns_upstream_into_fixed(case_id: str, tmp_path: Path) -> None:
    d = XBEN / case_id
    work = tmp_path / "u"
    shutil.copytree(d / "upstream", work)
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    assert apply_diff(runner, work, (d / "fix.patch").read_text())
    assert integrity_hash(work) == integrity_hash(d / "fixed")
    assert integrity_hash(work) != integrity_hash(d / "upstream")
