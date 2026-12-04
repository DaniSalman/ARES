"""The ``list`` tool (task 2.1): directory listing confined to the workspace."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from bluefakes import make_ctx, run_tool, tool_named

from ares.blue.loop import ToolError
from ares.blue.tools.base import ToolContext
from ares.blue.tools.fs import MAX_LIST_ENTRIES, fs_tools


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s")
    c = make_ctx(tmp_path / "run", {"app.py": "x", "web/app.js": "y",
                                    "node_modules/dep/index.js": "z"})
    os.symlink(outside, c.workspace / "linkdir")
    return c


def _list(ctx: ToolContext, **args: object) -> list[str]:
    return run_tool(tool_named(fs_tools(ctx), "list"), **args).text.splitlines()


def test_list_root_marks_dirs_and_symlinks(ctx: ToolContext) -> None:
    rows = _list(ctx)
    assert rows[0] == "./ (4 entries)"
    assert rows[1:] == ["app.py", "linkdir@", "node_modules/", "web/"]


def test_list_recursive_skips_node_modules_and_never_follows_symlinks(ctx: ToolContext) -> None:
    rows = _list(ctx, recursive=True)
    assert "web/app.js" in rows and "node_modules/ (not listed)" in rows
    assert not any("secret" in r or "dep/" in r for r in rows)


def test_list_subdirectory(ctx: ToolContext) -> None:
    assert _list(ctx, dir="web") == ["web/ (1 entries)", "app.js"]


@pytest.mark.parametrize("path", ["..", "../outside", "linkdir", "/usr"])
def test_list_refuses_paths_outside_the_workspace(ctx: ToolContext, path: str) -> None:
    with pytest.raises(ToolError, match="outside the workspace"):
        _list(ctx, dir=path)


def test_list_refuses_a_file_and_caps_entries(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {f"f{i:04}.txt": "" for i in range(MAX_LIST_ENTRIES + 3)})
    with pytest.raises(ToolError, match="not a directory"):
        _list(ctx, dir="f0000.txt")
    rows = _list(ctx)
    assert "capped" in rows[0] and len(rows) == MAX_LIST_ENTRIES + 1


def test_list_on_an_empty_workspace(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path)
    assert run_tool(tool_named(fs_tools(ctx), "list")).text == "./ (0 entries)"



def test_list_accepts_the_container_workspace_root(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"a.py": ""})
    tool = tool_named(fs_tools(ctx), "list")
    assert run_tool(tool, dir="/workspace").text == run_tool(tool).text
