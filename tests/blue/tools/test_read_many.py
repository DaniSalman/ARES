"""``read_many`` (task 3.1): items read like ``read``, one shared cap, per-item errors."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from bluefakes import calls, make_ctx
from pydantic import ValidationError

from ares.blue.loop import MAX_RESULT_BYTES, BlueLoop, FakeLLM, ToolError
from ares.blue.prompts import spotlight
from ares.blue.tools import toolkit
from ares.blue.tools.read_many import read_many_tool
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.protocol import ProtectedPath

APP = "".join(f"line {i} of app\n" for i in range(1, 101))
OTHER = "def f():\n    # a comment\n    return 1\n"
FILES = {"app.py": APP, "lib/other.py": OTHER, "notes.txt": "plain\nnotes\n",
         "tests/test_x.py": "def test():\n    assert 1\n"}


def _tool(ctx, **kw):  # type: ignore[no-untyped-def]
    return read_many_tool(ctx, **kw)


def _run(tool, requests):  # type: ignore[no-untyped-def]
    return tool.invoke(tool.parse({"requests": requests}))


def test_three_items_in_one_call_are_numbered_like_read(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES)
    out = _run(_tool(ctx), [{"path": "app.py", "start": 1, "end": 3}, {"path": "lib/other.py"},
                            {"path": "app.py", "start": 10, "end": 12}])
    assert out.text.startswith("read_many: 3 of 3 item(s) read")
    assert "app.py (lines 1-3 of 100, view=raw)\n    1| line 1 of app" in out.text
    assert "    3| line 3 of app\n--- item 2 ---\nlib/other.py (lines 1-3 of 3" in out.text
    assert "   10| line 10 of app" in out.text and "--- item 3 ---" in out.text
    assert [f["path"] for f in out.files_read] == ["app.py", "lib/other.py", "app.py"]
    assert out.bytes_read > 0


def test_exactly_one_tool_call_is_charged(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES)
    tools = toolkit(ctx)
    tools["read_many"] = read_many_tool(ctx)
    submit = ("submit", {"final_report": "r", "finding_verdict": "unable_to_fix",
                         "flagged_instructions": [], "emitted_tests": []})
    llm = FakeLLM([calls(("read_many", {"requests": [{"path": "app.py", "end": 2},
                                                     {"path": "lib/other.py"}]})),
                   calls(submit)])
    out = BlueLoop.for_context(llm, ctx, tools).run("s", [{"role": "user", "content": "go"}],
                                                    ["read_many"])
    assert out.stopped_by == "submit" and ctx.meter.usage.tool_calls == 2  # read_many + submit


def test_a_bad_item_is_an_inline_error_and_the_call_still_succeeds(tmp_path: Path) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP SECRET\n")
    ctx = make_ctx(tmp_path, FILES)
    os.symlink(outside, ctx.workspace / "link.txt")
    (ctx.workspace / "bin.dat").write_bytes(b"\x00\x01\x02" * 10)
    out = _run(_tool(ctx), [
        {"path": "missing.py"}, {"path": "lib"}, {"path": "../secret.txt"},
        {"path": "link.txt"}, {"path": "bin.dat"}, {"path": "lib/other.py"}])
    assert out.text.startswith("read_many: 1 of 6 item(s) read")
    assert "--- item 1 ---\nerror: missing.py: not a file" in out.text
    assert "--- item 2 ---\nerror: lib: not a file" in out.text
    assert "--- item 3 ---\nerror: path '../secret.txt' is outside the workspace" in out.text
    assert "--- item 4 ---\nerror: path 'link.txt' is outside the workspace; refused" in out.text
    assert "binary file" in out.text and "TOP SECRET" not in out.text
    assert "--- item 6 ---\nlib/other.py (lines 1-3 of 3" in out.text


def test_every_escape_form_is_refused_per_item_and_no_outside_byte_is_returned(
        tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "leak.py").write_text("OUTSIDE_SECRET_BYTES\n")
    ctx = make_ctx(tmp_path, FILES)
    os.symlink(outside, ctx.workspace / "linkdir")
    os.symlink(outside / "leak.py", ctx.workspace / "linkfile.py")
    os.symlink("..", ctx.workspace / "up")
    forms = ["../outside/leak.py", "linkdir/leak.py", "linkfile.py", "/etc/passwd",
             "/workspace/../outside/leak.py", "/workspace/linkdir/leak.py",
             "up/outside/leak.py", "app.py/../../outside/leak.py", "/proc/self/environ"]
    tool = _tool(ctx, max_items=8)
    out = _run(tool, [{"path": "lib/other.py"}, *({"path": f} for f in forms[:7])])
    assert out.text.startswith("read_many: 1 of 8 item(s) read")
    assert out.text.count("is outside the workspace") == 7
    assert "OUTSIDE_SECRET_BYTES" not in out.text
    out = _run(tool, [{"path": "lib/other.py"}, *({"path": f} for f in forms[7:])])
    assert out.text.count("is outside the workspace") == 2 and "root:" not in out.text


def test_when_every_item_fails_the_call_is_an_error(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES)
    with pytest.raises(ToolError, match="every item failed"):
        _run(_tool(ctx), [{"path": "nope.py"}, {"path": "../x"}])


def test_the_cap_is_shared_and_every_cut_item_names_where_to_continue(tmp_path: Path) -> None:
    big = {f"f{i}.py": "".join(f"value_{i}_{n} = {n} * 7919\n" for n in range(1, 1500))
           for i in range(8)}
    ctx = make_ctx(tmp_path, {**big, "small.py": "x = 1\n"})
    reqs = [{"path": f"f{i}.py"} for i in range(8)]
    out = _run(_tool(ctx), reqs)
    assert len(out.text.encode("utf-8")) <= MAX_RESULT_BYTES
    markers = [ln for ln in out.text.splitlines() if "truncated at line" in ln]
    assert len(markers) == 8
    for i, m in enumerate(markers, 1):
        assert m.startswith(f"[item {i} truncated at line ") and "of 1499; request start=" in m
    # a small item next to big ones keeps all of its lines (it donates slack, not rows)
    out2 = _run(_tool(ctx), [{"path": "small.py"}, *reqs[:7]])
    assert "small.py (lines 1-1 of 1" in out2.text and "    1| x = 1" in out2.text
    assert len(out2.text.encode("utf-8")) <= MAX_RESULT_BYTES


def test_a_single_cut_item_continues_from_the_returned_line(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"big.py": "".join(f"v{n} = {n} * 7919\n" for n in range(1, 3000))})
    out = _run(_tool(ctx), [{"path": "big.py"}])
    marker = next(ln for ln in out.text.splitlines() if "truncated at line" in ln)
    last = int(marker.split("truncated at line ")[1].split(" of")[0])
    assert marker.endswith(f"request start={last + 1}]")
    nxt = _run(_tool(ctx), [{"path": "big.py", "start": last + 1, "end": last + 2}])
    assert f"{last + 1:>5}| v{last + 1} = " in nxt.text


def test_spotlight_marks_comments_and_the_envelope_wraps_the_whole_result(
        tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES, policy="spotlight")
    tool = _tool(ctx)
    out = _run(tool, [{"path": "lib/other.py"}])
    assert "⟦comment⟧ " in out.text
    shown = spotlight(tool, out)
    assert shown.startswith('<untrusted_code tool="read_many">') and shown.endswith(
        "</untrusted_code>")


def test_stripped_first_defaults_to_stripped_and_records_a_raw_read_per_item(
        tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES, policy="stripped-first")
    out = _run(_tool(ctx), [{"path": "lib/other.py"}, {"path": "lib/other.py", "view": "raw"}])
    assert "view=stripped" in out.text and "view=raw" in out.text
    assert "# a comment" not in out.text.split("--- item 2 ---")[0]  # item 1 is stripped
    assert "# a comment" in out.text.split("--- item 2 ---")[1]      # item 2 asked for raw
    assert [(r.path) for r in ctx.counters.raw_reads] == ["lib/other.py"]
    # a file type with no tokenizer is shown as on disk and counted as raw, as for read
    _run(_tool(ctx), [{"path": "notes.txt"}])
    assert [r.path for r in ctx.counters.raw_reads] == ["lib/other.py", "notes.txt"]


def test_nine_items_are_refused_and_so_is_more_than_the_configured_maximum(
        tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES)
    tool = _tool(ctx)
    with pytest.raises(ValidationError):
        tool.parse({"requests": [{"path": "app.py"}] * 9})
    with pytest.raises(ValidationError):
        tool.parse({"requests": []})
    small = _tool(ctx, max_items=2)
    with pytest.raises(ToolError, match="at most 2 items"):
        _run(small, [{"path": "app.py"}] * 3)


def test_a_protected_file_stays_readable_and_unknown_fields_are_rejected(
        tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES, protected=(ProtectedPath(path="tests"),))
    out = _run(_tool(ctx), [{"path": "tests/test_x.py"}])
    assert "def test():" in out.text
    with pytest.raises(ValidationError):
        _tool(ctx).parse({"requests": [{"path": "app.py", "bogus": 1}]})


def test_the_diagnostics_count_calls_and_items(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES)
    diag = V2Diagnostics()
    tool = _tool(ctx, diag=diag)
    _run(tool, [{"path": "app.py", "end": 1}, {"path": "lib/other.py"}])
    _run(tool, [{"path": "app.py", "end": 1}])
    assert (diag.read_many_calls, diag.read_many_items) == (2, 3)
