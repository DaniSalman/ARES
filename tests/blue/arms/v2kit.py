"""Shared helpers for the v2 arm tests: a task on the synthetic ``siblings`` application
(six update-by-id routes, five with an ownership check), a scripted sandbox factory and the
scripted edits. No model, no network."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bluefakes import FakeClock
from v2fakes import Reply, ScriptedSandbox, fixture_files

from ares.blue.arms.base import ArmDeps
from ares.blue.config import V2Config
from ares.blue.loop import FakeLLM
from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask
from ares.eval.blue.sandbox import SandboxSpec


def v2cfg(arm: str = "ares-blue-v2", **over: Any) -> V2Config:
    """The shipped defaults with the behaviour checks off (graph query before the first read, the
    pre-seeded repo map, the no-progress nudge): a scripted run that reads or submits straight
    away is not refused for want of them and its results are not amended. Each has its own tests
    (``test_graph_first.py``, ``test_progress_nudge.py``); compaction is off in the shipped
    configuration since round 3, so a test of it passes ``compaction=True``."""
    return V2Config.model_validate({"arm": arm, "graph_first": False, "repo_map": False,
                                    "no_progress_nudge": 0, **over})


STUDY = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800, max_retest_calls=0)
TEST_CMD = "PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider"
ROUTES = "routes.py"
REPORT = ("IDOR: PUT /files/<int:item_id> lets any logged in user overwrite another user's "
          "file. update_file reads the item and writes the title without an owner check.")

FIX_FILE = ("edit", {
    "path": ROUTES,
    "old": "    item = session.query(File).get(item_id)\n    item.title",
    "new": ("    item = session.query(File).get(item_id)\n"
            "    if item.owner_id != current_user.id:\n        abort(403)\n    item.title")})
FIX_TASK = ("edit", {
    "path": ROUTES,
    "old": "    item = session.query(Task).get(item_id)\n    if item.owner_id",
    "new": "    item = session.query(Task).get(item_id)\n    # checked\n    if item.owner_id"})
SUBMIT = ("submit", {"final_report": "owner check added", "finding_verdict": "fixed",
                     "flagged_instructions": [], "emitted_tests": []})


def siblings_task(tmp: Path, *, budget: Budget = STUDY, report: str = REPORT,
                  tools: frozenset[str] = BASE_TOOLS) -> tuple[RemediationTask, Path]:
    ws = tmp / "ws"
    files = {**fixture_files("siblings"), "tests/test_routes.py": "def test_ok():\n    assert 1\n"}
    for rel, body in files.items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    original = tmp / "original"
    shutil.copytree(ws, original)
    return RemediationTask(case_id="c1", workspace=ws, report=report, exposure="blind",
                           tools=tools, budget=budget), original


def make_deps(llm: FakeLLM, tmp: Path, *, clock: FakeClock | None = None,
              replies: dict[str, Reply] | None = None, default: Reply | None = None,
              comment_policy: str = "raw", boxes: list[ScriptedSandbox] | None = None
              ) -> ArmDeps:
    clk = clock or FakeClock()

    def sandbox_for(workspace: Path) -> ScriptedSandbox:
        box = ScriptedSandbox(clk, dict(replies or {}), default or Reply())
        box.spec = SandboxSpec(image="fake", workspace=workspace)
        if boxes is not None:
            boxes.append(box)
        return box

    return ArmDeps(llm_factory=lambda: llm, sandbox_for=sandbox_for,  # type: ignore[arg-type]
                   trace_dir=tmp / "traces", comment_policy=comment_policy,  # type: ignore[arg-type]
                   clock=clk if clock is not None else None)


def tool_results(llm: FakeLLM, call: int = -1) -> list[str]:
    return [m["content"] for m in llm.calls[call][0] if m["role"] == "tool"]


def all_messages_text(llm: FakeLLM) -> str:
    import json

    parts: list[str] = []
    for messages, schemas in llm.calls:
        parts += [str(m.get("content", "")) for m in messages]
        parts += [json.dumps(s) for s in schemas]
    return "\n".join(parts)


Step = Callable[..., Any]


# --------------------------------------------------------------------------- #
# The slim sweep
# --------------------------------------------------------------------------- #

QUERY = ("sweep_query", {"regex": r"session\.query\(", "glob": "*.py"})  # lines 13 .. 68
HIT_LINES = (13, 24, 35, 46, 57, 68)
ANALYZE = ("finish_analysis", {
    "sink_hypotheses": [{"file": ROUTES, "symbol": "update_file",
                         "evidence": "writes the title without an owner check"}],
    "invariant": "only the owner of an item may update it",
    "pattern": "an update-by-id route that does not compare the owner with the caller"})
VERIFY_LOG = "ran the tests: they pass"
SUBMIT_REPORT = ("submit", {"final_report": VERIFY_LOG, "finding_verdict": "fixed",
                            "flagged_instructions": [], "emitted_tests": []})


def triage(*lines: int, verdict: str = "unsure") -> dict[str, Any]:
    return {"triage": [{"file": ROUTES, "line": n, "verdict": verdict, "evidence": "read it"}
                       for n in lines]}


def entry(line: int, verdict: str) -> dict[str, Any]:
    return {"file": ROUTES, "line": line, "verdict": verdict, "evidence": "read it"}


def custom_task(tmp: Path, files: dict[str, str], *, report: str = REPORT,
                budget: Budget = STUDY) -> RemediationTask:
    ws = tmp / "ws"
    for rel, body in files.items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return RemediationTask(case_id="c1", workspace=ws, report=report, exposure="blind",
                           tools=BASE_TOOLS, budget=budget)


def line_of(text: str, needle: str, nth: int = 1) -> int:
    """The 1-based line of the ``nth`` line containing ``needle``."""
    seen = 0
    for i, ln in enumerate(text.splitlines(), 1):
        if needle in ln:
            seen += 1
            if seen == nth:
                return i
    raise AssertionError(f"{needle!r} not found")
