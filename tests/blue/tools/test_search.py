"""The ``search`` tool (task 2.1): regex hits, glob filter, skipped dirs, hit cap."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from bluefakes import make_ctx, run_tool, tool_named

from ares.blue.loop import ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.fs import MAX_SEARCH_HITS, fs_tools


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("eval(OUTSIDE)\n")
    c = make_ctx(tmp_path / "run", {
        "app.py": "x = 1\nresult = eval(user_input)\n",
        "web/app.js": "const r = eval(q);\n",
        "node_modules/dep/index.js": "eval(dep)\n",
        "many.txt": "".join("hit\n" for _ in range(MAX_SEARCH_HITS + 5)),
        "blob.bin": b"\x00eval(\n",
    })
    (c.workspace / ".git").mkdir()
    (c.workspace / ".git" / "config").write_text("eval(git)\n")
    os.symlink(outside / "secret.py", c.workspace / "link.py")
    os.symlink(outside, c.workspace / "linkdir")
    return c


def _search(ctx: ToolContext, **args: object) -> ToolOutput:
    return run_tool(tool_named(fs_tools(ctx), "search"), **args)


def test_search_finds_hits_with_paths_and_lines(ctx: ToolContext) -> None:
    out = _search(ctx, pattern=r"eval\(")
    rows = out.text.splitlines()
    assert rows[0] == "2 hit(s)"
    assert rows[1:] == ["app.py:2: result = eval(user_input)", "web/app.js:1: const r = eval(q);"]
    assert out.files_read == ()  # a hit is not a read (localisation metrics)
    assert out.data == ({"path": "app.py", "line": 2}, {"path": "web/app.js", "line": 1})
    assert json.loads(str(out.attributes["ares.search_hits"])) == ["app.py:2", "web/app.js:1"]
    assert out.bytes_read == len("result = eval(user_input)") + len("const r = eval(q);")


def test_search_skips_git_node_modules_binaries_and_symlinks(ctx: ToolContext) -> None:
    text = _search(ctx, pattern="eval").text
    assert "node_modules" not in text and ".git" not in text and "blob.bin" not in text
    assert "OUTSIDE" not in text and "link" not in text


def test_search_glob_filter(ctx: ToolContext) -> None:
    out = _search(ctx, pattern="eval", glob="*.js")
    assert out.text.splitlines()[1:] == ["web/app.js:1: const r = eval(q);"]
    assert _search(ctx, pattern="eval", glob="web/*").text.startswith("1 hit(s)")


def test_search_caps_hits_and_says_so(ctx: ToolContext) -> None:
    out = _search(ctx, pattern="^hit$")
    head = out.text.splitlines()[0]
    assert head.startswith(f"{MAX_SEARCH_HITS} hit(s)") and "capped" in head
    assert len(out.text.splitlines()) == MAX_SEARCH_HITS + 1
    assert "capped" not in _search(ctx, pattern="result").text


def test_search_no_match_and_bad_regex(ctx: ToolContext) -> None:
    assert _search(ctx, pattern="zzz-nothing").text == "no matches"
    with pytest.raises(ToolError, match="bad regular expression"):
        _search(ctx, pattern="(")
