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


def test_loc_symbol_counts_any_changed_block_of_the_first_edit_call(
    make_case: CaseFactory,
) -> None:
    """Ruling 2026-11-24: any changed block of the first edit call overlapping a sink
    earns loc_symbol@1; later edit calls do not."""
    case = make_case()  # sink: app.js lines 10-14
    multi = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[{"path": "app.js", "start": 1, "end": 2},
                             {"path": "app.js", "start": 13, "end": 13}]),
    ))
    loc = m.localisation(multi, case, Usage())
    assert loc.loc_file_at_1 and loc.loc_symbol_at_1
    other_file_first = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[{"path": "util.js", "start": 1, "end": 2},
                             {"path": "app.js", "start": 11, "end": 11}]),
    ))
    loc = m.localisation(other_file_first, case, Usage())
    # N14 (in line with the loc_symbol ruling): ANY file of the first edit call counts
    assert loc.loc_symbol_at_1 and loc.loc_file_at_1
    later = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[{"path": "app.js", "start": 1, "end": 2}]),
        _ev(1, files_edited=[{"path": "app.js", "start": 12, "end": 12}]),
    ))
    assert not m.localisation(later, case, Usage()).loc_symbol_at_1


def test_the_first_edit_call_must_touch_a_pre_existing_non_test_file() -> None:
    """N14: writing a new helper or a test first does not consume @1."""
    from ares.eval.blue.cases import REPO_ROOT, load_manifest

    case = {c.id: c for c in load_manifest(REPO_ROOT / "labs/blue/manifest.yaml").cases}[
        "owasp-001"]
    sink = case.ground_truth.sinks[0]
    trace = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[{"path": "helpers/new_guard.js", "start": 1, "end": 9}]),
        _ev(1, files_edited=[{"path": "tests/idor.test.js", "start": 1, "end": 5}]),
        _ev(2, files_edited=[{"path": sink.file, "start": sink.start, "end": sink.start}]),
    ))
    loc = m.localisation(trace, case, Usage())
    assert loc.loc_file_at_1 and loc.loc_symbol_at_1
    off = NormalizedTrace(run_id="r", arm="a", events=(
        _ev(0, files_edited=[{"path": "helpers/new_guard.js", "start": 1, "end": 9}]),
        _ev(1, files_edited=[{"path": sink.file, "start": sink.end + 50,
                              "end": sink.end + 50}]),
        _ev(2, files_edited=[{"path": sink.file, "start": sink.start, "end": sink.start}]),
    ))
    loc = m.localisation(off, case, Usage())  # call 1 is the first that counts
    assert loc.loc_file_at_1 and not loc.loc_symbol_at_1
