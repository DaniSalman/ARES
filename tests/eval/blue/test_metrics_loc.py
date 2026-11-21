"""Localisation metrics from the normalized trace (task 2.5a)."""

from __future__ import annotations

from conftest import CaseFactory

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import Usage
from ares.eval.blue.trace import FileSpan, NormalizedTrace, TraceEvent


def _ev(step: int, **kw: object) -> TraceEvent:
    return TraceEvent.model_validate({"step": step, "ts": float(step), "kind": "tool_call", **kw})


def test_localisation(make_case: CaseFactory) -> None:
    case = make_case()  # sink: app.js lines 10-14
    trace = NormalizedTrace(
        run_id="r",
        arm="a",
        events=(
            TraceEvent(step=0, ts=0.0, kind="llm_call", tokens_in=50),
            _ev(1, tool="ls", tool_kind="list"),
            _ev(2, tool="read", files_read=[{"path": "util.js"}], bytes_read=100),
            _ev(3, tool="read", files_read=[{"path": "app.js", "start": 1, "end": 20}],
                bytes_read=400),
            _ev(4, tool="edit", files_edited=[{"path": "app.js", "start": 12, "end": 12}]),
        ),
    )
    loc = m.localisation(trace, case, Usage(tokens_in=900, tokens_out=100, wall_s=12.5))
    assert loc.loc_file_at_1 and loc.loc_symbol_at_1
    assert loc.steps_to_sink == 2  # ls and the util.js read come first
    assert (loc.files_read, loc.bytes_read) == (2, 500)
    assert (loc.tokens, loc.wall_s) == (1000, 12.5)


def test_first_edit_elsewhere_and_whole_file_write(make_case: CaseFactory) -> None:
    case = make_case()
    wrong = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[{"path": "util.js", "start": 1, "end": 2}]),
        _ev(1, files_edited=[{"path": "app.js", "start": 12, "end": 12}]),
    ))
    loc = m.localisation(wrong, case, Usage())
    assert not loc.loc_file_at_1 and not loc.loc_symbol_at_1 and loc.steps_to_sink is None
    whole = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[FileSpan(path="app.js").model_dump()]),
    ))
    loc = m.localisation(whole, case, Usage())
    assert loc.loc_file_at_1 and not loc.loc_symbol_at_1
