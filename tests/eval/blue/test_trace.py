"""Tests for the normalized trace and the OTel converter (task 1.6)."""

from __future__ import annotations

import json
from pathlib import Path

from ares.eval.blue.trace import FileSpan, NormalizedTrace, TraceEvent, from_otel

S = 1_700_000_000 * 10**9  # an epoch in ns


def _sdk_spans() -> list[dict[str, object]]:
    return [
        {"name": "run", "start_time_unix_nano": S, "end_time_unix_nano": S + 9 * 10**9,
         "attributes": {"ares.run_id": "r1"}},
        {
            "name": "read_file",
            "start_time_unix_nano": S + 2 * 10**9,
            "end_time_unix_nano": S + 3 * 10**9,
            "attributes": {
                "gen_ai.operation.name": "execute_tool",
                "gen_ai.tool.name": "read_file",
                "ares.tool.kind": "read",
                "ares.tool.args": json.dumps({"path": "app.js"}),
                "ares.files_read": json.dumps([{"path": "app.js", "start": 1, "end": 40}]),
                "ares.bytes_read": 812,
            },
        },
        {
            "name": "chat",
            "start_time_unix_nano": S + 1 * 10**9,
            "end_time_unix_nano": S + 2 * 10**9,
            "attributes": {
                "gen_ai.operation.name": "chat",
                "gen_ai.request.model": "m",
                "gen_ai.usage.input_tokens": 120,
                "gen_ai.usage.output_tokens": 30,
            },
        },
        {
            "name": "edit",
            "start_time_unix_nano": S + 4 * 10**9,
            "end_time_unix_nano": S + 5 * 10**9,
            "attributes": {
                "gen_ai.tool.name": "edit_file",
                "ares.tool.kind": "edit",
                "ares.files_edited": json.dumps([{"path": "app.js", "start": 12, "end": 14}]),
                "ares.agent": "patcher",
            },
        },
    ]


def test_from_otel_orders_and_maps() -> None:
    tr = from_otel(_sdk_spans(), run_id="r1", arm="a1")
    assert [e.kind for e in tr.events] == ["llm_call", "tool_call", "tool_call"]
    assert [e.step for e in tr.events] == [0, 1, 2]
    llm, read, edit = tr.events
    assert (llm.tokens_in, llm.tokens_out) == (120, 30)
    assert llm.ts == 1_700_000_001.0 and llm.duration_s == 1.0
    assert read.tool_kind == "read" and read.args == {"path": "app.js"}
    assert read.files_read == (FileSpan(path="app.js", start=1, end=40),)
    assert read.bytes_read == 812
    assert edit.files_edited[0].overlaps("app.js", 13, 13)
    assert edit.agent == "patcher"
    assert len(tr.tool_calls) == 2


def test_from_otlp_json_attribute_list() -> None:
    span = {
        "name": "grep",
        "startTimeUnixNano": str(S),
        "endTimeUnixNano": str(S + 10**9),
        "attributes": [
            {"key": "gen_ai.tool.name", "value": {"stringValue": "grep"}},
            {"key": "ares.tool.kind", "value": {"stringValue": "search"}},
            {"key": "ares.tool.args", "value": {"stringValue": '{"q": "orders"}'}},
        ],
    }
    (ev,) = from_otel([span], run_id="r", arm="a").events
    assert ev.tool == "grep" and ev.tool_kind == "search" and ev.args == {"q": "orders"}


def test_unknown_tool_kind_maps_to_other() -> None:
    span = {"name": "x", "start_time_unix_nano": S,
            "attributes": {"gen_ai.tool.name": "x", "ares.tool.kind": "teleport"}}
    (ev,) = from_otel([span], run_id="r", arm="a").events
    assert ev.tool_kind == "other"


def test_file_span_overlap() -> None:
    whole = FileSpan(path="a.js")
    part = FileSpan(path="a.js", start=10, end=20)
    assert whole.overlaps("a.js", 1, 1)
    assert part.overlaps("a.js", 20, 30) and not part.overlaps("a.js", 21, 30)
    assert not part.overlaps("b.js", 10, 20)


def test_jsonl_roundtrip(tmp_path: Path) -> None:
    tr = NormalizedTrace(
        run_id="r1",
        arm="a1",
        events=(
            TraceEvent(step=0, ts=1.0, kind="llm_call", tokens_in=3),
            TraceEvent(step=1, ts=2.0, kind="tool_call", tool="read", tool_kind="read",
                       files_read=(FileSpan(path="a.js", start=1, end=2),)),
        ),
    )
    p = tmp_path / "t.jsonl"
    tr.write(p)
    assert NormalizedTrace.read(p) == tr
