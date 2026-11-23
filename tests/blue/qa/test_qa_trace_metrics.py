"""QA (M1): what the Blue tools put in the trace, as the eval localisation metric sees it.

Each test runs the real tools through :class:`BlueLoop` with a :class:`RunTracer`,
exports the normalized trace and scores it with
:func:`ares.eval.blue.metrics.localisation` (eval design: ``loc_symbol@1`` is "the
first symbol the arm *edits*", ``steps_to_sink`` is "tool calls made before the
first read of the sink symbol", ``files_read``/``bytes_read`` is "how much the arm
explored").

Tests marked ``xfail(strict=True, reason="QA-<n>")`` demonstrate a reported bug.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bluefakes import FakeSandbox, make_ctx

from ares.blue.loop import BlueLoop, FakeLLM, LLMReply, tool_call
from ares.blue.tools import toolkit
from ares.blue.tracing import RunTracer
from ares.eval.blue import metrics
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.protocol import Usage

SINK_FILE = "app.js"  # sink: app.js lines 10-14 (getOrder)
APP_JS = "".join(f"const line{i} = {i};\n" for i in range(1, 21))
SUBMIT = ("submit", {"final_report": "r", "finding_verdict": "fixed"})


def _case() -> BlueCase:
    return BlueCase.model_validate({
        "id": "c1", "base": "001", "corpus": "C-pub", "split": "dev",
        "source": "cases/c1/src", "report": {"blind": "b", "full": "f"},
        "ground_truth": {
            "sinks": [{"file": SINK_FILE, "start": 10, "end": 14, "symbol": "getOrder"}],
            "reference_fix": "cases/c1/fix.patch",
        },
        "oracles": {"poc": "p.py", "poc_variants": ["v.py"],
                    "functional": {"GET /o": "t.py"}, "health": {}},
        "route_map": {"GET /o": {"file": SINK_FILE, "symbol": "getOrder"}},
        "protected_paths": ["package.json"],
    })


def _localise(tmp_path: Path, steps: list[tuple[str, dict[str, Any]]],
              files: dict[str, str] | None = None) -> metrics.LocMetrics:
    tracer = RunTracer()
    ctx = make_ctx(tmp_path / "run", files or {SINK_FILE: APP_JS, "util.js": "x\n"},
                   sandbox=FakeSandbox(), tracer=tracer)
    tools = toolkit(ctx)
    script = [LLMReply(tool_calls=[tool_call(n, a)]) for n, a in [*steps, SUBMIT]]
    out = BlueLoop(FakeLLM(script), tools, ctx.meter, ctx.tracer).run(
        "sys", [], set(tools) - {"submit"})
    assert out.stopped_by == "submit"
    return metrics.localisation(tracer.normalized("r", "ares-blue-single"), _case(), Usage())


# --------------------------------------------------------------------------- #
# Controls (pass today): the edit and read tools feed the metric correctly
# --------------------------------------------------------------------------- #


def test_control_line_ranged_edit_localises_the_symbol(tmp_path: Path) -> None:
    loc = _localise(tmp_path, [("edit", {"path": SINK_FILE, "old": "const line12 = 12;",
                                         "new": "const line12 = 0;"})])
    assert loc.loc_file_at_1 and loc.loc_symbol_at_1


def test_control_edit_outside_the_sink_does_not_localise_the_symbol(tmp_path: Path) -> None:
    loc = _localise(tmp_path, [("edit", {"path": SINK_FILE, "old": "const line2 = 2;",
                                         "new": "const line2 = 0;"})])
    assert loc.loc_file_at_1 and not loc.loc_symbol_at_1


def test_control_read_of_the_sink_sets_steps_to_sink(tmp_path: Path) -> None:
    loc = _localise(tmp_path, [("list", {}), ("read", {"path": "util.js"}),
                               ("read", {"path": SINK_FILE, "start": 9, "end": 11})])
    assert loc.steps_to_sink == 2 and loc.files_read == 2


# --------------------------------------------------------------------------- #
# QA-a: a whole-file write is credited as localising the sink symbol
# --------------------------------------------------------------------------- #


def test_whole_file_write_does_not_localise_the_symbol(tmp_path: Path) -> None:
    """QA-a (fixed by M1-fix 1): a write that rewrites the whole file records no line
    range, so it localises the file but no symbol."""
    rewritten = "".join(f"const line{i} = {i * 10};\n" for i in range(1, 21))
    loc = _localise(tmp_path, [("write", {"path": SINK_FILE, "text": rewritten})])
    assert loc.loc_file_at_1  # the file is right
    assert not loc.loc_symbol_at_1  # ... but a whole-file rewrite localises no symbol


def test_control_a_one_line_write_localises_like_the_same_edit(tmp_path: Path) -> None:
    """Pushback on QA-a's original example: a write that changes only line 12 (inside
    the sink) records exactly that line, so it is credited as the identical `edit` is.
    The tool used must not change the metric for the same change."""
    loc = _localise(tmp_path, [("write", {"path": SINK_FILE,
                                          "text": APP_JS.replace("= 12;", "= 0;")})])
    assert loc.loc_file_at_1 and loc.loc_symbol_at_1


# --------------------------------------------------------------------------- #
# QA-b: search hits are recorded as files_read spans
# --------------------------------------------------------------------------- #


MANY = {SINK_FILE: APP_JS, **{f"lib/m{i}.js": "const line12 = 1;\n" for i in range(30)}}


def test_one_search_does_not_count_as_reading_every_file_it_hits(tmp_path: Path) -> None:
    loc = _localise(tmp_path, [("search", {"pattern": r"line12 ="})], MANY)
    assert loc.files_read == 0  # no file was opened; today: 31


def test_a_search_hit_is_not_a_read_of_the_sink_symbol(tmp_path: Path) -> None:
    loc = _localise(tmp_path, [("search", {"pattern": r"line12 ="}),
                               ("read", {"path": SINK_FILE})], MANY)
    assert loc.steps_to_sink == 1  # the read; today: 0 (the search)
