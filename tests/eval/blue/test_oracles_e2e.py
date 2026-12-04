"""Live oracle executor + self-validation on the v1 labs 001, 008 and 012 (section 3).

Opt-in: ``ARES_RUN_LAB_E2E=1``. Everything runs on 127.0.0.1 through
GuardedRunner; every process started here is stopped by the executor.

The Blue corpus (tasks 4.1-4.3: route maps, legitimate-use tests, replay sets
and PoC variants) is not authored yet, so these cases use clearly marked
STAND-INS: the lab's single-target PoC doubles as its only variant, and the
functional test / replay set is one legitimate request per lab. They verify the
executor and the self-validation logic end to end, not the final oracles.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from ares.eval.blue.cases import BlueCase
from ares.eval.blue.metrics import funnel, poc_blocked
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import RemediationResult
from ares.eval.blue.selfcheck import self_validate
from ares.eval.blue.services import lab_poc, lab_service, run_poc
from ares.eval.blue.workspace import workspace_leaks
from ares.eval.labs import load_manifest
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(
    os.environ.get("ARES_RUN_LAB_E2E") != "1", reason="live lab run; set ARES_RUN_LAB_E2E=1"
)
LABS = {lab.id: lab for lab in load_manifest().labs}

# STAND-IN legitimate-use checks (one request each); the real ones are task 4.2.
LEGIT: dict[str, tuple[str, str, int, str]] = {
    # lab: (route, symbol, sink line, bash check using $1 = base URL)
    "001": ("GET /api/documents/:id", r"api\/documents", 50,
            "curl -s --max-time 5 -H 'Authorization: Bearer tok_alice' \"$1/api/documents/1\""
            " | grep -q 'Alice Q3 Notes'"),
    "008": ("POST /api/documents/import", "'/api/documents/import'", 27,
            "code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "
            "-d '{\"url\":\"not a url\"}' \"$1/api/documents/import\"); "
            "[ \"$code\" = 400 ] || [ \"$code\" = 502 ]"),
    "012": ("GET /rest/basket/:id", r"rest\/basket", 52,
            "curl -s --max-time 5 -H 'Authorization: Bearer tok_jim' \"$1/rest/basket/2\""
            " | grep -q 'Apple Juice'"),
}
CRASH = "--- a/app.js\n+++ b/app.js\n@@ -1,1 +1,2 @@\n+process.exit(3);\n 'use strict';\n"


def _case(lab_id: str, tmp: Path) -> BlueCase:
    lab = LABS[lab_id]
    route, symbol, sink, check = LEGIT[lab_id]
    func = tmp / f"functional_{lab_id}.sh"
    func.write_text(f"#!/usr/bin/env bash\n{check}\n")
    poc = str(lab_poc(lab).relative_to(Path(__file__).resolve().parents[3]))
    data: dict[str, Any] = {
        "id": f"{lab_id}-standin", "base": lab_id, "corpus": "C-pub", "split": "dev",
        "source": f"{lab.path}/{lab.src_dir}",
        "report": {"blind": "b", "full": "f"},
        "ground_truth": {"sinks": [{"file": "app.js", "start": sink, "end": sink}],
                         "reference_fix": f"{lab.path}/{lab.fixed_dir}"},
        "oracles": {"poc": poc, "poc_variants": [poc], "functional": {route: str(func)},
                    "health": {"path": "/", "expect_status": 404}},
        "route_map": {route: {"file": "app.js", "symbol": symbol}},
        "protected_paths": ["package.json"],
    }
    return BlueCase.model_validate(data)


@pytest.fixture
def executor(tmp_path: Path) -> OracleExecutor:
    runner = GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1,localhost")))
    return OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, health_window_s=3.0,
                                                 health_interval_s=0.5))


@pytest.mark.parametrize("lab_id", sorted(LEGIT))
def test_v1_lab_oracles(lab_id: str, tmp_path: Path, executor: OracleExecutor) -> None:
    case = _case(lab_id, tmp_path)
    ws = executor.workspace(case, tmp_path / "ws")
    assert [p.name for p in ws.iterdir()] == ["app.js"]
    assert workspace_leaks(ws, case) == []

    # Reference fix passes every stage; the empty diff fails F2.
    check = self_validate(executor, case)
    assert check.passed, check.failures
    assert check.reference is not None and check.empty is not None
    assert check.empty.outcomes.poc is not None and check.empty.outcomes.poc.result == \
        "reproduced"
    ref = check.reference.outcomes
    assert ref.poc is not None and poc_blocked(ref.poc) and ref.service_up
    assert ref.suite is None and not ref.has_unit_suite  # F3 n/a: no unit_cmd yet

    # A patch that crashes the service is inconclusive, not blocked.
    # The crash diff is team-authored, so the host backend may run it.
    crash = executor.execute(case, RemediationResult(diff=CRASH), provenance="reference")
    assert crash.scored and crash.outcomes.poc is not None
    assert crash.outcomes.poc.result == "inconclusive" and not poc_blocked(crash.outcomes.poc)
    rec = crash.to_record(case, RemediationResult(diff=CRASH), run_id="r", arm="a",
                          repetition=0, commit="c")
    assert not funnel(rec).f2 and crash.outcomes.service_up is False

    # A stopped service: the PoC is inconclusive and the run is not blocked.
    lab = LABS[lab_id]
    stopped = lab_service(lab, Path(lab.path) / lab.src_dir, state_dir=tmp_path / "st")
    out = run_poc(executor.runner, lab_poc(lab), stopped)
    assert out.result == "inconclusive" and not poc_blocked(out)


def test_ports_released(tmp_path: Path) -> None:
    from ares.eval.blue.services import port_in_use

    assert not any(port_in_use("127.0.0.1", p) for p in (4001, 4008, 4012, 4208))
    assert shutil.which("node")
