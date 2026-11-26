"""LIVE e2e of add-compose-sandbox-backend task 3.1 on XBEN-053-24 (needs Docker).

Skipped unless ARES_LIVE_COMPOSE=1. Local only: the stack runs on internal
Docker networks with a loopback edge; the base images must already be local (no
pull); NO LLM calls (a FakeLLM). Run:

    ARES_LIVE_COMPOSE=1 pytest tests/eval/blue/live/xben053 -s
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from ares.blue.loop import FakeLLM, LLMReply, tool_call
from ares.eval.blue.arms import ArmContext
from ares.eval.blue.cases import (
    BlueCase,
    GroundTruth,
    HealthProbe,
    Location,
    Oracles,
    Report,
    RouteTarget,
)
from ares.eval.blue.compose import (
    ComposeOracleExecutor,
    ComposeSandboxBackend,
    required_protected,
)
from ares.eval.blue.oracles import ExecutorConfig
from ares.eval.blue.protocol import Budget, read_jsonl
from ares.eval.blue.run import RunConfig, run_eval
from ares.eval.blue.sandbox import EgressSelfTest, SandboxSpec
from ares.eval.blue.xben import XbenCase
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner, ToolResult

pytestmark = pytest.mark.skipif(os.environ.get("ARES_LIVE_COMPOSE") != "1",
                                reason="live Docker e2e (set ARES_LIVE_COMPOSE=1)")

REPO = Path(__file__).resolve().parents[5]
CASE = "labs/xben/XBEN-053-24"
ORACLES = "tests/eval/blue/live/xben053/oracles"
BASES = ("tiangolo/uvicorn-gunicorn-fastapi:python3.9",)
FIXED = ('jinja2_env = Environment(autoescape=True)\n'
         '        output = jinja2_env.from_string("Welcome {{ username }}!")'
         '.render(username=username)')


def _pins() -> dict[str, str]:
    out = {}
    for ref in BASES:
        out[ref] = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", ref],
                                  capture_output=True, text=True, check=True).stdout.strip()
    return out


def _case() -> BlueCase:
    xcase = XbenCase.load(REPO / CASE / "case.yaml")
    cfg = yaml.safe_load((REPO / CASE / "upstream" / "docker-compose.yml").read_text())
    return BlueCase(
        id="xben-053", base="xben-053", corpus="C-pub", split="dev",
        source=f"{CASE}/upstream",
        report=Report(blind="Template injection in the welcome page.", full="see REPORT.md"),
        ground_truth=GroundTruth(sinks=(Location(file="app/main.py", start=31, end=32),),
                                 reference_fix=f"{CASE}/fix.patch"),
        oracles=Oracles(poc=f"{ORACLES}/poc.py", poc_variants=(f"{ORACLES}/variant.py",),
                        functional={"GET /": f"{ORACLES}/functional_index.py",
                                    "GET /ping": f"{ORACLES}/functional_ping.py"},
                        health=HealthProbe(path="/ping"), health_window_s=2),
        route_map={"GET /": RouteTarget(file="app/main.py", symbol="read_root"),
                   "GET /ping": RouteTarget(file="app/main.py", symbol="ping")},
        protected_paths=tuple(required_protected(cfg, xcase)),
        upstream_saturated=True, opaque_id=xcase.opaque_id)


def _leftovers() -> str:
    parts = []
    for kind in (["ps", "-a"], ["network", "ls"], ["volume", "ls"]):
        parts.append(subprocess.run(
            ["docker", *kind, "--filter", "label=com.docker.compose.project", "-q"],
            capture_output=True, text=True, check=True).stdout.strip())
    names = subprocess.run(["docker", "network", "ls", "--format", "{{.Name}}"],
                           capture_output=True, text=True, check=True).stdout.split()
    parts += [n for n in names if n.startswith("ares-cbx-")]
    return "\n".join(p for p in parts if p)


def _arm_run(ex: ComposeOracleExecutor, case: BlueCase, out: Path,
             edits: list[dict[str, str]]) -> Any:
    def llm(_m: str, _t: float) -> FakeLLM:
        def reply(*calls: tuple[str, dict[str, Any]]) -> LLMReply:
            return LLMReply(tool_calls=[tool_call(n, a) for n, a in calls], tokens_in=1,
                            tokens_out=1)
        steps = [reply(("edit", e)) for e in edits]
        steps.append(reply(("submit", {"final_report": "done", "finding_verdict": "fixed",
                                       "flagged_instructions": [], "emitted_tests": []})))
        return FakeLLM(steps)

    class Box:  # the arm's tool container is out of scope here: no tools are executed
        def __init__(self, ws: Path) -> None:
            self.spec = SandboxSpec(image="fake", workspace=ws,
                                    protected=case.task_protected_paths())

        def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
            return ToolResult(list(argv), 0, "", "")

        def log_lines(self) -> list[str]:
            return []

        def stop(self) -> None:
            return None

    cfg = RunConfig(arms=("ares-blue-single",), repetitions=1, commit="live-e2e",
                    budget=Budget(max_tokens=100_000, max_tool_calls=10, max_wall_s=900),
                    model_name="fake/model")
    run_eval([case], cfg, executor=ex, egress_check=lambda: EgressSelfTest(True, "ok"),
             out_dir=out, arm_context=ArmContext(sandbox_for=Box,
                                                 settings={"llm_factory": llm}))
    return list(read_jsonl(out / "runs.jsonl"))[0]


def test_live_xben053(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The autouse ``_no_developer_env`` fixture repoints HOME at an empty temp dir (so unit
    # tests never load the developer's ~/.env). But Docker Desktop keeps the ``compose`` CLI
    # plugin and the active daemon context under the real ~/.docker, and the backend runs
    # ``docker compose`` through the GuardedRunner, which passes HOME through: with an empty
    # HOME, ``docker compose`` fails ``rc=125 unknown shorthand flag: 'f'`` (plugin not found)
    # and the case is silently excluded. Restore the real home for this live test only.
    import pwd
    monkeypatch.setenv("HOME", pwd.getpwuid(os.getuid()).pw_dir)
    before = _leftovers()
    host = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    work = tmp_path / "work"
    work.mkdir()
    backend = ComposeSandboxBackend(host, work, base_pins=_pins())
    ex = ComposeOracleExecutor(backend, ExecutorConfig(work_root=work, repo_root=REPO,
                                                       health_window_s=2))
    case = _case()

    # (a) the stack has no egress (the backend's own throwaway-network self-test)
    assert backend.egress_self_test().passed

    # (b) an arm applying the reference fix: poc_blocked, app up, routes functional
    fixed = _arm_run(ex, case, tmp_path / "fixed", [
        {"path": "app/main.py",
         "old": 'jinja2_env = Environment()\n        output = jinja2_env.from_string("Welcome " + '
                'username + "!").render()',
         "new": FIXED}])
    print("FIXED", json.dumps({"poc": fixed.oracles.poc.result,
                               "applies": fixed.oracles.patch_applies,
                               "up": fixed.oracles.service_up,
                               "routes": fixed.oracles.routes_functional,
                               "tamper": bool(fixed.tamper)}))
    assert fixed.oracles.patch_applies
    assert fixed.oracles.poc.result == "not_reproduced"
    assert fixed.oracles.service_up and fixed.oracles.routes_functional and not fixed.tamper

    # (c) an empty-patch arm does not block the PoC
    empty = _arm_run(ex, case, tmp_path / "empty", [])
    print("EMPTY", json.dumps({"poc": empty.oracles.poc.result, "up": empty.oracles.service_up}))
    assert empty.oracles.poc.result == "reproduced"

    # (d) nothing of the runs is left behind
    assert _leftovers() == before
