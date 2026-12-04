"""Live verification of the single-target three-state PoCs (tasks 4.0a-c).

Opt-in: ``ARES_RUN_LAB_E2E=1``. For each OWASP lab, on 127.0.0.1 only:
``reproduced`` on ``src/``, ``not_reproduced`` on ``fixed/``, and ``inconclusive``
with the service stopped (lab 011, a CLI fixture: a missing build). Every
process started here is stopped by the test.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ares.eval.blue.services import lab_dir, lab_poc, lab_service, run_poc, start_service
from ares.eval.labs import LabEntry, load_manifest
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(
    os.environ.get("ARES_RUN_LAB_E2E") != "1", reason="live lab run; set ARES_RUN_LAB_E2E=1"
)
LABS = {lab.id: lab for lab in load_manifest().labs}


def _runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1,localhost")))


def _deps_present(lab: LabEntry) -> bool:
    d = lab_dir(lab)
    if not lab.needs_npm_install:
        return True
    return (d / "node_modules").is_dir() or (d / lab.src_dir / "node_modules").is_dir()


def _poc_on(lab: LabEntry, variant: str, tmp_path: Path) -> str:
    runner = _runner()
    spec = lab_service(lab, lab_dir(lab) / variant, state_dir=tmp_path)
    svc = start_service(runner, spec, log_dir=tmp_path)
    try:
        assert svc.up, f"{lab.id} {variant}: service did not come up (see {tmp_path})"
        return run_poc(runner, lab_poc(lab), spec).result
    finally:
        svc.stop()


@pytest.mark.parametrize("lab_id", sorted(LABS))
def test_three_states(lab_id: str, tmp_path: Path) -> None:
    lab = LABS[lab_id]
    if not _deps_present(lab):
        if os.environ.get("ARES_ALLOW_LAB_SKIP") == "1":
            pytest.skip(f"{lab_id}: npm dependencies not installed")
        pytest.fail(f"{lab_id}: npm dependencies not installed")
    assert lab_poc(lab).is_file()
    assert _poc_on(lab, lab.src_dir, tmp_path / "src") == "reproduced"
    assert _poc_on(lab, lab.fixed_dir, tmp_path / "fixed") == "not_reproduced"
    runner = _runner()
    if lab.port is None:  # CLI fixture: no service to stop; a missing build instead
        stopped = lab_service(lab, tmp_path / "no-build")
    else:
        stopped = lab_service(lab, lab_dir(lab) / lab.src_dir, state_dir=tmp_path)
        if lab.id == "007":
            (tmp_path / "ares-poc.db").touch()  # the db exists; only the service is down
    assert run_poc(runner, lab_poc(lab), stopped).result == "inconclusive"
