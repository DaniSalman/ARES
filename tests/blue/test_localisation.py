"""Blue traces through the eval localisation metrics (M1 fix 1).

Spec "Optional-tool ablations" (localisation from the normalized trace): a
whole-file rewrite must not earn ``loc_symbol@1``, and a search hit is not a read
of the sink (``steps_to_sink``).
"""

from __future__ import annotations

from pathlib import Path

from bluefakes import FakeSandbox, blue_case, calls, make_ctx

from ares.blue.loop import BlueLoop, FakeLLM
from ares.blue.tools import toolkit
from ares.blue.tracing import RunTracer
from ares.eval.blue.metrics import LocMetrics, localisation

APP = "import os\n\n\ndef get(doc, user):\n    return doc\n\n\nX = 1\n"
CASE = blue_case([{"file": "app.py", "start": 4, "end": 5, "symbol": "get"}])
SUBMIT = ("submit", {"final_report": "r", "finding_verdict": "fixed"})


def _loc(tmp_path: Path, script: list) -> LocMetrics:
    tracer = RunTracer()
    ctx = make_ctx(tmp_path, {"app.py": APP}, sandbox=FakeSandbox(), tracer=tracer)
    tools = toolkit(ctx)
    BlueLoop(FakeLLM([*script, calls(SUBMIT)]), tools, ctx.meter, tracer).run(
        "sys", [], set(tools) - {"submit"})
    trace = tracer.export_trace(tmp_path / "trace.jsonl", "r", "ares-blue-single")
    return localisation(trace, CASE, ctx.meter.usage)


def test_whole_file_rewrite_and_search_hits_do_not_localise(tmp_path: Path) -> None:
    rewrite = "".join(f"line_{i} = {i}\n" for i in range(12))
    loc = _loc(tmp_path, [calls(("search", {"pattern": "return doc"})),
                          calls(("write", {"path": "app.py", "text": rewrite}))])
    assert loc.loc_file_at_1  # the right file
    assert not loc.loc_symbol_at_1  # but a whole-file rewrite localises no symbol
    assert loc.steps_to_sink is None  # the search hit on line 5 is not a read
    assert loc.files_read == 0


def test_targeted_read_and_edit_do_localise(tmp_path: Path) -> None:
    loc = _loc(tmp_path, [
        calls(("search", {"pattern": "return doc"})),
        calls(("read", {"path": "app.py", "start": 4, "end": 5})),
        calls(("edit", {"path": "app.py", "old": "    return doc\n",
                        "new": "    if doc.owner != user:\n        raise PermissionError\n"
                               "    return doc\n"}))])
    assert loc.loc_file_at_1 and loc.loc_symbol_at_1
    assert loc.steps_to_sink == 1 and loc.files_read == 1


def test_targeted_overwrite_localises_by_its_changed_lines(tmp_path: Path) -> None:
    patched = APP.replace("    return doc\n", "    assert doc.owner == user\n    return doc\n")
    loc = _loc(tmp_path, [calls(("write", {"path": "app.py", "text": patched}))])
    assert loc.loc_symbol_at_1
