"""Blind rendering of live OWASP lab findings (task 5.3). Opt-in: ``ARES_RUN_LAB_E2E=1``.

Runs every lab's ``poc.sh`` through GuardedRunner on 127.0.0.1 and checks the
blind report of each confirmed finding. ``ARES_REFRESH_LAB_FINDINGS=1`` also
rewrites the recorded fixture ``data/owasp_lab_findings.json``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_render import _keeps_impact, _leaks

from ares.eval.blue.render import render_blind
from ares.eval.labs import load_manifest, run_lab
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(
    os.environ.get("ARES_RUN_LAB_E2E") != "1", reason="live lab run; set ARES_RUN_LAB_E2E=1"
)


def test_live_lab_findings_render_blind() -> None:
    runner = GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1,localhost")))
    recorded = {}
    for lab in load_manifest().labs:
        res = run_lab(lab, runner)
        assert res.finding is not None, f"{lab.id}: {res.status} {res.reason}"
        blind = render_blind(res.finding)
        assert _leaks(blind, res.finding) == [], lab.id
        assert _keeps_impact(blind, res.finding), blind
        recorded[lab.id] = res.finding.model_dump(mode="json", exclude={"created_at"})
    if os.environ.get("ARES_REFRESH_LAB_FINDINGS") == "1":
        out = Path(__file__).parent / "data" / "owasp_lab_findings.json"
        out.write_text(json.dumps(recorded, indent=1, sort_keys=True))
