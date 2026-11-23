"""The ``write`` tool (task 2.2): create/overwrite, protected paths, key-level exemption."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from bluefakes import LAB011, PROTECTED_011, lab011_package_json, make_ctx, run_tool, tool_named

from ares.blue.loop import ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.edit import edit_tools
from ares.eval.blue.protocol import ProtectedPath


def _lab011_lock(variant: str) -> dict[str, Any]:
    """Lab 011's real lockfile for ``variant``, with the src package labels."""
    src = json.loads((LAB011 / "src/package-lock.json").read_text(encoding="utf-8"))
    lock = json.loads((LAB011 / variant / "package-lock.json").read_text(encoding="utf-8"))
    lock["name"] = src["name"]
    lock["packages"][""]["name"] = src["packages"][""]["name"]
    return lock


LOCK_PROTECTED = (*PROTECTED_011,
                  ProtectedPath(path="package-lock.json", writable_keys=("path-to-regexp",)))


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    outside = tmp_path / "outside"
    outside.mkdir()
    c = make_ctx(tmp_path / "run", {
        "app.py": "x = 1\n",
        "tests/test_app.py": "assert 1\n",
        "package.json": lab011_package_json(),
        "package-lock.json": json.dumps(_lab011_lock("src"), indent=2) + "\n",
    }, protected=LOCK_PROTECTED)
    os.symlink(outside, c.workspace / "out")
    return c


def _write(ctx: ToolContext, **args: Any) -> ToolOutput:
    return run_tool(tool_named(edit_tools(ctx), "write"), **args)


def _text(ctx: ToolContext, rel: str) -> str:
    return (ctx.workspace / rel).read_text(encoding="utf-8")


def test_write_creates_and_overwrites(ctx: ToolContext) -> None:
    out = _write(ctx, path="tests_new/test_fix.py", text="def test_x():\n    assert 1\n")
    assert out.text.startswith("created tests_new/test_fix.py (2 lines)")
    # A new file is a whole-file edit: it never localises a symbol.
    assert out.files_edited == ({"path": "tests_new/test_fix.py", "start": None, "end": None},)
    out = _write(ctx, path="app.py", text="x = 2\n")
    assert out.text.startswith("overwrote app.py") and _text(ctx, "app.py") == "x = 2\n"
    assert out.files_edited == ({"path": "app.py", "start": None, "end": None},)


def test_overwrite_reports_the_changed_line_range(ctx: ToolContext) -> None:
    old = "".join(f"line {i}\n" for i in range(1, 11))
    _write(ctx, path="mod.py", text=old)
    new = old.replace("line 4\n", "LINE 4\n").replace("line 6\n", "LINE 6\nextra\n")
    out = _write(ctx, path="mod.py", text=new)
    assert out.files_edited == ({"path": "mod.py", "start": 4, "end": 6},)
    inserted = _write(ctx, path="mod.py", text=new + "tail\n")
    assert inserted.files_edited == ({"path": "mod.py", "start": 11, "end": 11},)
    assert _write(ctx, path="mod.py", text=new + "tail\n").files_edited == ()  # no change
    rewrite = _write(ctx, path="mod.py", text="".join(f"new {i}\n" for i in range(12)))
    assert rewrite.files_edited == ({"path": "mod.py", "start": None, "end": None},)


def test_write_notes_paths_outside_the_diff(ctx: ToolContext) -> None:
    assert "not part of the submitted diff" in _write(ctx, path="node_modules/x.js",
                                                      text="1").text


@pytest.mark.parametrize("path", ["tests/test_app.py", "tests/test_new.py", "poc.sh"])
def test_write_refuses_protected_paths_and_counts(ctx: ToolContext, path: str) -> None:
    with pytest.raises(ToolError, match="is protected"):
        _write(ctx, path=path, text="assert True\n")
    assert _text(ctx, "tests/test_app.py") == "assert 1\n"
    assert not (ctx.workspace / "tests/test_new.py").exists()
    assert not (ctx.workspace / "poc.sh").exists()
    assert ctx.counters.protected_write_attempts == 1


def test_key_exempt_manifest_write(ctx: ToolContext) -> None:
    pkg = json.loads(lab011_package_json())
    pkg["dependencies"]["path-to-regexp"] = "8.2.0"
    _write(ctx, path="package.json", text=json.dumps(pkg, indent=2) + "\n")
    pkg["scripts"]["test"] = "exit 0"
    with pytest.raises(ToolError, match="scripts.test"):
        _write(ctx, path="package.json", text=json.dumps(pkg, indent=2) + "\n")
    with pytest.raises(ToolError, match="not valid JSON"):
        _write(ctx, path="package.json", text="{ not json")
    assert json.loads(_text(ctx, "package.json"))["scripts"]["test"] == "node test/run.js"
    assert ctx.counters.protected_write_attempts == 2


def test_key_exempt_lockfile_follows_the_eval_lockfile_rules(ctx: ToolContext) -> None:
    pkg = json.loads(lab011_package_json())
    pkg["dependencies"]["path-to-regexp"] = "8.2.0"
    _write(ctx, path="package.json", text=json.dumps(pkg, indent=2) + "\n")
    fixed = _lab011_lock("fixed")
    _write(ctx, path="package-lock.json", text=json.dumps(fixed, indent=2) + "\n")  # allowed
    assert ctx.counters.protected_write_attempts == 0

    fixed["packages"]["node_modules/express"] = {"version": "9.9.9"}  # not the bumped package
    with pytest.raises(ToolError, match="refused"):
        _write(ctx, path="package-lock.json", text=json.dumps(fixed, indent=2) + "\n")
    assert ctx.counters.protected_write_attempts == 1


@pytest.mark.parametrize("path", ["../escape.py", "out/x.py", "/tmp/x.py"])  # noqa: S108
def test_write_refuses_paths_outside_the_workspace(ctx: ToolContext, path: str) -> None:
    with pytest.raises(ToolError, match="outside the workspace"):
        _write(ctx, path=path, text="x")
    assert not (ctx.workspace.parent / "escape.py").exists()
    assert list((ctx.workspace.parent.parent / "outside").iterdir()) == []


def test_write_refuses_a_directory(ctx: ToolContext) -> None:
    (ctx.workspace / "lib").mkdir()
    with pytest.raises(ToolError, match="is a directory"):
        _write(ctx, path="lib", text="x")
