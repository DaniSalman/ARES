"""Shared helpers for the arm tests (scripted FakeLLM runs on a tiny workspace)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from ares.blue.tracing import RunTracer
from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask

APP = ("def get(doc, user):\n"
       "    return doc\n"
       "\n"
       "def put(doc, user, body):\n"
       "    doc.body = body\n"
       "    return doc\n")
TESTS = "def test_a():\n    assert 1\n"
FIX = ("edit", {"path": "app.py", "old": "def get(doc, user):\n    return doc\n",
                "new": "def get(doc, user):\n    return doc if doc.owner == user else None\n"})
SUBMIT = ("submit", {"final_report": "owner check added", "finding_verdict": "fixed",
                     "flagged_instructions": [], "emitted_tests": []})
BIG = Budget(max_tokens=500_000, max_tool_calls=200, max_wall_s=3600, max_retest_calls=5)


def make_task(tmp: Path, *, budget: Budget = BIG, tools: frozenset[str] = BASE_TOOLS,
              files: dict[str, str] | None = None) -> tuple[RemediationTask, Path]:
    """A task on ``tmp/ws`` and an untouched ``tmp/original`` copy to diff against."""
    ws = tmp / "ws"
    ws.mkdir(parents=True)
    for rel, body in (files or {"app.py": APP, "tests/test_app.py": TESTS}).items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    original = tmp / "original"
    shutil.copytree(ws, original)
    task = RemediationTask(case_id="c1", workspace=ws, report="IDOR on GET /doc/{id}",
                           exposure="blind", tools=tools, budget=budget)
    return task, original


def offered(schemas: list[dict[str, Any]]) -> set[str]:
    return {s["function"]["name"] for s in schemas}


class TracerSpy:
    """Keeps every RunTracer the arms build, to inspect span attributes."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tracers: list[RunTracer] = []
        spy = self

        class Recording(RunTracer):
            def __init__(self, **kw: Any) -> None:
                super().__init__(**kw)
                spy.tracers.append(self)

            def shutdown(self) -> None:  # keep the spans readable after the run
                pass

        monkeypatch.setattr("ares.blue.arms.base.RunTracer", Recording)

    def tool_attrs(self, tool: str) -> list[dict[str, Any]]:
        return [dict(s.attributes or {}) for t in self.tracers for s in t.finished_spans()
                if (s.attributes or {}).get("gen_ai.tool.name") == tool]
