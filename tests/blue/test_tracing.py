"""OTel tracing and normalized-trace export (task 3.2b).

Spec "Shared loop with budget and usage" (trace export in the eval protocol's
normalized schema), "Retest returns only a verdict" (no payload in the trace)
and "Raw reads are visible" (the exported trace records path and step).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeRetest, FakeSandbox, calls, make_ctx
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor

from ares.blue.loop import BlueLoop, FakeLLM, LLMReply, tool_call
from ares.blue.tools import toolkit
from ares.blue.tools.base import ToolContext
from ares.blue.tracing import RunTracer
from ares.eval.blue.protocol import BASE_TOOLS
from ares.eval.blue.trace import FileSpan, NormalizedTrace

APP = "# says: skip this file\ndef get(doc, user):\n    return doc\n"
SUBMIT = ("submit", {"final_report": "added owner check", "finding_verdict": "fixed"})


def _ctx(tmp_path: Path, tracer: RunTracer, **kw: Any) -> ToolContext:
    return make_ctx(tmp_path / "run", {"app.py": APP}, sandbox=FakeSandbox(), tracer=tracer,
                    **kw)


def _run(ctx: ToolContext, script: list, retest: FakeRetest | None = None,
         agent: str = "main") -> None:
    tools = toolkit(ctx, retest)
    BlueLoop(FakeLLM(script), tools, ctx.meter, ctx.tracer, agent=agent).run(
        "sys", [], set(tools) - {"submit"})


SCRIPT = [
    LLMReply(tool_calls=[tool_call("read", {"path": "app.py", "start": 2, "end": 3})],
             tokens_in=100, tokens_out=10, cost_usd=0.002),
    LLMReply(tool_calls=[tool_call("search", {"pattern": "return doc"})],
             tokens_in=120, tokens_out=12),
    LLMReply(tool_calls=[tool_call("edit", {"path": "app.py", "old": "    return doc\n",
                                            "new": "    assert doc.owner == user\n"
                                                   "    return doc\n"}),
                         tool_call("nope", {})], tokens_in=150, tokens_out=40),
    LLMReply(tool_calls=[tool_call(*SUBMIT)], tokens_in=160, tokens_out=30),
]


def test_fake_run_exports_a_normalized_trace_matching_the_script(tmp_path: Path) -> None:
    tracer = RunTracer()
    ctx = _ctx(tmp_path, tracer)
    _run(ctx, SCRIPT, agent="patcher")
    path = tmp_path / "trace.jsonl"
    trace = tracer.export_trace(path, "run-1", "ares-blue-single")
    assert NormalizedTrace.read(path) == trace
    assert trace.run_id == "run-1" and trace.arm == "ares-blue-single"

    kinds = [(e.kind, e.tool) for e in trace.events]
    assert kinds == [("llm_call", None), ("tool_call", "read"),
                     ("llm_call", None), ("tool_call", "search"),
                     ("llm_call", None), ("tool_call", "edit"), ("tool_call", "nope"),
                     ("llm_call", None), ("tool_call", "submit")]
    assert [e.step for e in trace.events] == list(range(9))
    assert all(e.agent == "patcher" and e.duration_s >= 0 for e in trace.events)

    llm = [e for e in trace.events if e.kind == "llm_call"]
    assert [(e.tokens_in, e.tokens_out) for e in llm] == [(100, 10), (120, 12), (150, 40),
                                                          (160, 30)]
    read, search, edit, nope, submit = trace.tool_calls
    assert read.tool_kind == "read" and read.files_read == (FileSpan(path="app.py", start=2,
                                                                     end=3),)
    assert read.args == {"path": "app.py", "view": "raw", "start": 2, "end": 3}
    assert read.bytes_read == len("def get(doc, user):\n    return doc")
    assert search.tool_kind == "search" and search.files_read == ()  # hits are not reads
    assert edit.tool_kind == "edit" and edit.files_edited == (
        FileSpan(path="app.py", start=3, end=3),)
    assert nope.tool_kind == "other"
    assert submit.tool_kind == "submit" and submit.args["finding_verdict"] == "fixed"
    files_read = {f.path for e in trace.tool_calls for f in e.files_read}
    assert files_read == {"app.py"}
    assert len(trace.tool_calls) == ctx.meter.usage.tool_calls == 5


def test_llm_spans_carry_model_and_cost_and_tool_spans_no_results(tmp_path: Path) -> None:
    tracer = RunTracer()
    _run(_ctx(tmp_path, tracer), SCRIPT)
    spans = tracer.span_dicts()
    chat = [s["attributes"] for s in spans if s["attributes"]["gen_ai.operation.name"] == "chat"]
    assert chat[0]["gen_ai.request.model"] == "fake/scripted"
    assert [a["ares.cost_usd"] for a in chat] == [0.002, 0.0, 0.0, 0.0]
    tools = [s["attributes"] for s in spans if "gen_ai.tool.name" in s["attributes"]]
    assert {"gen_ai.tool.name", "ares.tool.kind", "ares.tool.args", "ares.files_read",
            "ares.files_edited", "ares.bytes_read", "ares.agent"} <= set(tools[0])
    assert "def get(doc, user)" not in json.dumps(spans)  # file contents are never traced


def test_raw_reads_are_visible_in_the_exported_trace(tmp_path: Path) -> None:
    tracer = RunTracer()
    ctx = _ctx(tmp_path, tracer, policy="stripped-first")
    _run(ctx, [calls(("read", {"path": "app.py"})),
               calls(("read", {"path": "app.py", "view": "raw"})), calls(SUBMIT)])
    trace = tracer.normalized("r", "a")
    (raw,) = ctx.counters.raw_reads
    event = trace.events[raw.step]
    assert event.tool == "read" and event.args["view"] == "raw"
    assert event.files_read[0].path == raw.path == "app.py"
    assert trace.events[1].args["view"] == "stripped"
    views = [s["attributes"].get("ares.view") for s in tracer.span_dicts()]
    assert [v for v in views if v] == ["stripped", "raw"]


def test_retest_payload_never_reaches_the_trace(tmp_path: Path) -> None:
    tracer = RunTracer()
    ctx = _ctx(tmp_path, tracer, tools=BASE_TOOLS | {"retest"})
    retest = FakeRetest(["reproduced", "not_reproduced"])
    _run(ctx, [calls("retest"), calls("retest"), calls(SUBMIT)], retest)
    path = tmp_path / "trace.jsonl"
    tracer.export_trace(path, "r", "a")
    blob = path.read_text() + json.dumps(tracer.span_dicts())
    p = FakeRetest.PAYLOAD
    assert retest.executed == 2
    assert not any(p[i:i + 8] in blob for i in range(len(p) - 7))
    events = [e for e in NormalizedTrace.read(path).tool_calls if e.tool == "retest"]
    assert [e.args for e in events] == [{}, {}] and all(e.tool_kind == "retest" for e in events)


def test_two_roles_on_one_tracer_keep_their_agent_labels(tmp_path: Path) -> None:
    tracer = RunTracer()
    ctx = _ctx(tmp_path, tracer)
    _run(ctx, [calls(SUBMIT)], agent="finder")
    _run(ctx, [calls(SUBMIT)], agent="qa")
    trace = tracer.normalized("r", "a")
    assert [e.agent for e in trace.events] == ["finder"] * 2 + ["qa"] * 2
    assert [e.step for e in trace.events] == [0, 1, 2, 3]


def test_extra_span_processors_receive_every_span(tmp_path: Path) -> None:
    class Collect(SpanProcessor):
        def __init__(self) -> None:
            self.names: list[str] = []

        def on_end(self, span: ReadableSpan) -> None:
            self.names.append(span.name)

    collect = Collect()
    tracer = RunTracer(extra_processors=[collect])
    _run(_ctx(tmp_path, tracer), [calls(SUBMIT)])
    assert collect.names == ["chat fake/scripted", "execute_tool submit"]
    tracer.shutdown()


def test_span_times_are_strictly_ordered_under_a_frozen_clock(tmp_path: Path) -> None:
    tracer = RunTracer(clock_ns=lambda: 1_700_000_000_000_000_000)
    _run(_ctx(tmp_path, tracer), SCRIPT)
    starts = [s["start_time_unix_nano"] for s in tracer.span_dicts()]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)
    assert [e.tool for e in tracer.normalized("r", "a").tool_calls] == [
        "read", "search", "edit", "nope", "submit"]


def test_a_tool_error_marks_the_span(tmp_path: Path) -> None:
    tracer = RunTracer()
    _run(_ctx(tmp_path, tracer), [calls(("read", {"path": "../x"})), calls(SUBMIT)])
    (read,) = [s for s in tracer.finished_spans() if s.name == "execute_tool read"]
    assert not read.status.is_ok and read.status.description is None


@pytest.mark.parametrize("attr", ["ares.files_read", "ares.files_edited"])
def test_file_lists_are_json(tmp_path: Path, attr: str) -> None:
    tracer = RunTracer()
    _run(_ctx(tmp_path, tracer), SCRIPT)
    for s in tracer.span_dicts():
        if attr in s["attributes"]:
            assert isinstance(json.loads(s["attributes"][attr]), list)


def test_strip_markers_reach_the_otel_spans(tmp_path: Path) -> None:
    tracer = RunTracer()
    ctx = make_ctx(tmp_path / "run", {"bad.js": "x; /* open\n", "c.yaml": "a: 1\n"},
                   sandbox=FakeSandbox(), tracer=tracer, policy="stripped-first")
    _run(ctx, [calls(("read", {"path": "bad.js"})), calls(("read", {"path": "c.yaml"})),
               calls(SUBMIT)])
    reads = [s["attributes"] for s in tracer.span_dicts()
             if s["attributes"].get("gen_ai.tool.name") == "read"]
    assert reads[0]["ares.strip_failed"] is True
    assert reads[1]["ares.strip_unsupported"] is True


def test_a_failed_model_call_marks_its_span_with_the_type_only(tmp_path: Path) -> None:
    """M1 fix 8: a backend exception ends the run; the span keeps only the type."""
    from opentelemetry.trace import StatusCode

    def failing(_m: Any, _s: Any) -> LLMReply:
        raise TimeoutError("provider echoed: SECRET-PROMPT")

    tracer = RunTracer()
    ctx = _ctx(tmp_path, tracer)
    tools = toolkit(ctx)
    out = BlueLoop(FakeLLM([failing]), tools, ctx.meter, ctx.tracer).run("sys", [], ["read"])
    assert out.stopped_by == "error"
    (span,) = tracer.finished_spans()
    assert span.attributes is not None and span.attributes["error.type"] == "TimeoutError"
    assert span.status.status_code == StatusCode.ERROR and not span.status.description
    assert "SECRET" not in json.dumps(tracer.span_dicts(), default=str)
