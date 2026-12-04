"""Service start recipes, PoC parsing and the PoC argument guard (tasks 3.1, 3.2, 4.0a-c)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from ares.eval.blue.services import (
    BASH,
    lab_dir,
    lab_poc,
    lab_service,
    parse_poc,
)
from ares.eval.labs import load_manifest
from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

LABS = {lab.id: lab for lab in load_manifest().labs}


@pytest.mark.parametrize(
    ("rc", "out", "expected"),
    [
        (0, "reproduced\n", "reproduced"),
        (1, "diag\nnot_reproduced\n", "not_reproduced"),
        (2, "inconclusive\n", "inconclusive"),
        (1, "reproduced\n", "inconclusive"),  # exit code disagrees
        (0, "", "inconclusive"),
        (-1, "reproduced\n", "inconclusive"),  # timed out
        (0, "REPRODUCED: yes\n", "inconclusive"),
    ],
)
def test_parse_poc(rc: int, out: str, expected: str) -> None:
    assert parse_poc(rc, out) == expected


def test_every_lab_has_a_single_target_poc() -> None:
    for lab in LABS.values():
        poc = lab_poc(lab)
        assert poc.is_file() and poc.stat().st_mode & 0o111, lab.id
        assert (lab_dir(lab) / lab.poc).is_file()  # the original poc.sh is kept


@pytest.mark.parametrize(
    "bad",
    ["", "http://evil.example:80", "http://127.0.0.1:4001@evil.example", "https://127.0.0.1:4001",
     "http://127.0.0.1:4001/x", "http://10.0.0.1:4001"],
)
def test_poc_refuses_non_loopback_base_url(bad: str) -> None:
    # Rejected before any request is made: exit 2, "inconclusive".
    res = subprocess.run(  # noqa: S603 - fixed argv, local script
        [BASH, str(lab_poc(LABS["001"])), bad], capture_output=True, text=True, timeout=10,
        check=False,
    )
    assert (res.returncode, res.stdout.strip()) == (2, "inconclusive")


def test_lab_011_poc_refuses_missing_workspace(tmp_path: Path) -> None:
    res = subprocess.run(  # noqa: S603 - fixed argv, local script
        [BASH, str(lab_poc(LABS["011"])), str(tmp_path / "none")],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert (res.returncode, res.stdout.strip()) == (2, "inconclusive")


def test_lab_service_recipes(tmp_path: Path) -> None:
    s1 = lab_service(LABS["001"], tmp_path)
    assert s1.kind == "http" and s1.main and s1.main.env == {"PORT": "4001"}
    assert s1.poc_args == ("http://127.0.0.1:4001",) and s1.scope_target == "127.0.0.1:4001"
    s7 = lab_service(LABS["007"], tmp_path, state_dir=tmp_path / "state", port=5007)
    assert s7.main and s7.main.env["DBFILE"].endswith("ares-poc.db")
    assert s7.poc_args == ("http://127.0.0.1:5007", s7.main.env["DBFILE"])
    s8 = lab_service(LABS["008"], tmp_path)
    assert len(s8.secondaries) == 1 and s8.secondaries[0].port == 4208
    assert s8.secondaries[0].cwd == lab_dir(LABS["008"])  # oracle infra, not the workspace
    assert s8.poc_args[1].startswith("http://127.0.0.1:4208/")
    s11 = lab_service(LABS["011"], tmp_path)
    assert s11.kind == "cli" and s11.poc_args == (str(tmp_path.resolve()),)


def test_guarded_start_scope_checks_and_stops(tmp_path: Path) -> None:
    runner = GuardedRunner(ScopeGuard(load_allowlist("127.0.0.1")))
    with pytest.raises(ScopeError):
        runner.start([sys.executable, "-c", "pass"], target="169.254.169.254:80")
    marker = tmp_path / "started"
    code = f"import time, pathlib; pathlib.Path({str(marker)!r}).write_text('x'); time.sleep(60)"
    h = runner.start([sys.executable, "-c", code], target="127.0.0.1:1", log_path=tmp_path / "l")
    try:
        for _ in range(50):
            if marker.exists():
                break
            time.sleep(0.1)
        assert h.alive() and marker.exists()
    finally:
        h.stop()
    assert not h.alive()
    h.stop()  # idempotent
