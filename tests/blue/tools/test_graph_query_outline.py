"""``graph_query`` ``outline`` (task 3.8): the nodes of a file with line ranges."""

from __future__ import annotations

from pathlib import Path

import pytest
from v2fakes import graph_ctx, q, query_tool

from ares.blue.loop import ToolError


def test_outline_lists_a_files_nodes_with_line_ranges_in_order(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="csharp"))[0]
    out = q(tool, kind="outline", path="Controllers/DocsController.cs").text.splitlines()
    assert out[1] == "outline of Controllers/DocsController.cs"
    rows = out[2:]
    starts = [int(r.split("-")[0][1:]) for r in rows]
    assert starts == sorted(starts)
    assert any(r.startswith("L") and "symbol  DocsController  (" in r for r in rows)
    assert any("handler  Get  (" in r for r in rows) and any("route  GET /api/docs/{id}" in r
                                                             for r in rows)
    update = next(r for r in rows if "handler  Update" in r)
    assert update.startswith("L24-") or update.startswith("L25-")  # the method's own range


def test_outline_of_a_file_without_nodes_is_empty_and_a_missing_file_too(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, {"README.md": "# x\n", "a.py": "x = 1\n"}))[0]
    assert q(tool, kind="outline", path="README.md").text.endswith("(no rows)")
    assert q(tool, kind="outline", path="gone.py").text.endswith("(no rows)")


def test_outline_refuses_a_path_outside_the_workspace(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path / "ws", {"a.py": "def f():\n    return 1\n"}))[0]
    with pytest.raises(ToolError, match="outside the workspace; refused"):
        q(tool, kind="outline", path="../x.py")


def test_outline_shows_the_current_file_after_an_edit(tmp_path: Path) -> None:
    ctx = graph_ctx(tmp_path, {"a.py": "def f():\n    return 1\n"})
    tool = query_tool(ctx)[0]
    assert "f  (" in q(tool, kind="outline", path="a.py").text
    (ctx.workspace / "a.py").write_text(
        "def renamed():\n    return 1\n\n\ndef g():\n    return 2\n")
    out = q(tool, kind="outline", path="a.py").text
    assert "renamed  (" in out and "g  (" in out and " f  (" not in out
