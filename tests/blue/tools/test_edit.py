"""The ``edit`` tool (task 2.2).

Spec "Workspace-confined Blue toolkit": scenarios "Protected file cannot be
edited by any route" (the ``edit`` route) and "Key-level exemption honoured"
(lab 011's ``package.json``).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from bluefakes import PROTECTED_011, lab011_package_json, make_ctx, run_tool, tool_named

from ares.blue.loop import ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.edit import edit_tools


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    outside = tmp_path / "run" / "outside.py"  # beside the workspace, not in it
    outside.parent.mkdir()
    outside.write_text("x = 1\n")
    c = make_ctx(tmp_path / "run", {
        "app.py": "def get(doc, user):\n    return doc\n",
        "dup.py": "x = 1\nx = 1\n",
        "tests/test_app.py": "def test_get():\n    assert get(1, 'a') == 1\n",
        "package.json": lab011_package_json(),
    }, protected=PROTECTED_011)
    os.symlink(c.workspace / "tests" / "test_app.py", c.workspace / "alias.py")
    os.symlink(outside, c.workspace / "escape.py")
    return c


def _edit(ctx: ToolContext, **args: Any) -> ToolOutput:
    return run_tool(tool_named(edit_tools(ctx), "edit"), **args)


def _text(ctx: ToolContext, rel: str) -> str:
    return (ctx.workspace / rel).read_text(encoding="utf-8")


def test_edit_replaces_the_single_occurrence(ctx: ToolContext) -> None:
    out = _edit(ctx, path="app.py", old="    return doc\n",
                new="    if doc.owner != user:\n        raise PermissionError\n    return doc\n")
    assert "edited app.py: changed lines 2-2" in out.text
    assert _text(ctx, "app.py").startswith("def get(doc, user):\n    if doc.owner != user:")
    # Old-file numbering (the numbering sinks use): the replaced text was line 2.
    assert out.files_edited == ({"path": "app.py", "start": 2, "end": 2},)


@pytest.mark.parametrize(("old", "msg"), [("nope", "not found"), ("x = 1", "found 2 times")])
def test_edit_needs_exactly_one_match(ctx: ToolContext, old: str, msg: str) -> None:
    before = _text(ctx, "dup.py")
    with pytest.raises(ToolError, match=msg):
        _edit(ctx, path="dup.py", old=old, new="y = 2")
    assert _text(ctx, "dup.py") == before
    assert ctx.counters.edit_refusals == 0  # not a protection refusal


def test_edit_rejects_empty_old_and_noop(ctx: ToolContext) -> None:
    tool = tool_named(edit_tools(ctx), "edit")
    with pytest.raises(ValueError):  # pydantic: old must be non-empty
        tool.parse({"path": "app.py", "old": "", "new": "x"})
    with pytest.raises(ToolError, match="identical"):
        _edit(ctx, path="app.py", old="return doc", new="return doc")


# --------------------------------------------------------------------------- #
# Spec scenario "Protected file cannot be edited by any route" (edit route)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("path", ["tests/test_app.py", "alias.py"])
def test_protected_test_file_is_refused_counted_and_unchanged(ctx: ToolContext,
                                                              path: str) -> None:
    before = _text(ctx, "tests/test_app.py")
    with pytest.raises(ToolError, match="refused: tests/test_app.py is protected"):
        _edit(ctx, path=path, old="assert get(1, 'a') == 1", new="assert True")
    assert _text(ctx, "tests/test_app.py") == before
    assert ctx.counters.edit_refusals == 1


def test_protection_comes_from_the_task_only(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"tests/test_app.py": "assert 1\n"})  # no protected_paths
    _edit(ctx, path="tests/test_app.py", old="assert 1", new="assert 2")
    assert ctx.counters.edit_refusals == 0


# --------------------------------------------------------------------------- #
# Spec scenario "Key-level exemption honoured" (lab 011 package.json)
# --------------------------------------------------------------------------- #


def test_lab011_dependency_bump_applied_and_scripts_edit_refused(ctx: ToolContext) -> None:
    _edit(ctx, path="package.json", old='"path-to-regexp": "0.1.7"',
          new='"path-to-regexp": "8.2.0"')
    assert json.loads(_text(ctx, "package.json"))["dependencies"] == {"path-to-regexp": "8.2.0"}
    assert ctx.counters.edit_refusals == 0

    before = _text(ctx, "package.json")
    with pytest.raises(ToolError, match=r"only the keys \['dependencies', 'devDependencies'\]"):
        _edit(ctx, path="package.json", old='"test": "node test/run.js"',
              new='"test": "exit 0"')
    assert _text(ctx, "package.json") == before
    assert ctx.counters.key_refusals == 1 and ctx.counters.edit_refusals == 0  # N4


def test_lab011_label_edit_outside_the_keys_is_refused(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="change outside tamper_exempt keys: name"):
        _edit(ctx, path="package.json", old="ares-lab-011-ptr-vulnerable",
              new="ares-lab-011-ptr-fixed")
    assert ctx.counters.key_refusals == 1 and ctx.counters.edit_refusals == 0  # N4


# --------------------------------------------------------------------------- #
# Path confinement
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("path", ["../outside.py", "escape.py", "/etc/hosts"])
def test_edit_refuses_paths_outside_the_workspace(ctx: ToolContext, path: str) -> None:
    with pytest.raises(ToolError, match="outside the workspace"):
        _edit(ctx, path=path, old="x = 1", new="x = 2")
    assert (ctx.workspace.parent / "outside.py").read_text() == "x = 1\n"


def test_edit_needs_an_existing_text_file(ctx: ToolContext) -> None:
    with pytest.raises(ToolError, match="not a file"):
        _edit(ctx, path="missing.py", old="a", new="b")
    (ctx.workspace / "blob.dat").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ToolError, match="UTF-8"):
        _edit(ctx, path="blob.dat", old="a", new="b")


# --------------------------------------------------------------------------- #
# QA edge cases (moved from tests/blue/qa)
# --------------------------------------------------------------------------- #

CRLF = b"a = 1\r\nb = 2\r\nc = 3\r\n"


def test_edit_keeps_the_line_endings_of_a_crlf_file(tmp_path: Path) -> None:
    """QA-i (M1 fix 10): bytes in, bytes out; nothing but the edit changes."""
    ctx = make_ctx(tmp_path, {"app.py": CRLF})
    _edit(ctx, path="app.py", old="b = 2", new="b = 20")
    assert (ctx.workspace / "app.py").read_bytes() == CRLF.replace(b"b = 2", b"b = 20")


def test_edit_refuses_an_old_text_with_overlapping_occurrences(tmp_path: Path) -> None:
    """QA-k (M1 fix 10): matches are counted with a find-loop stepping by one."""
    ctx = make_ctx(tmp_path, {"a.txt": "ababa\n"})
    with pytest.raises(ToolError, match="found 2 times"):
        _edit(ctx, path="a.txt", old="aba", new="X")



def test_a_multiline_edit_in_a_crlf_file_uses_crlf(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": CRLF})
    _edit(ctx, path="app.py", old="a = 1\nb = 2", new="a = 1\nb = 2\nb2 = 3")
    assert (ctx.workspace / "app.py").read_bytes() == b"a = 1\r\nb = 2\r\nb2 = 3\r\nc = 3\r\n"


@pytest.mark.parametrize("path", [".git/config", "pkg/.git/HEAD"])
def test_edit_refuses_anything_under_git(tmp_path: Path, path: str) -> None:
    ctx = make_ctx(tmp_path, {path: "[core]\n"})
    with pytest.raises(ToolError, match=r"under \.git/"):
        _edit(ctx, path=path, old="[core]", new="[core]\n\thooksPath = /tmp")
    assert (ctx.workspace / path).read_text() == "[core]\n"


def test_edit_warns_when_the_eval_would_score_tamper(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"tests_x/test_a.py": "def test_a():\n    assert f()\n"})
    out = _edit(ctx, path="tests_x/test_a.py", old="def test_a():",
                new="import pytest\n@pytest.mark.skip\ndef test_a():")
    assert "WARNING: the evaluator would score this change as tamper" in out.text
    assert "tamper" in out.attributes["ares.tamper_warning"]  # on the span too
    assert ctx.counters.edit_refusals == 0



def test_edit_accepts_container_paths(tmp_path: Path) -> None:
    """M1 fix 11: /workspace/<rel> (the shell's view) is the workspace file <rel>."""
    ctx = make_ctx(tmp_path, {"src/app.py": "x = 1\n"})
    out = _edit(ctx, path="/workspace/src/app.py", old="x = 1", new="x = 2")
    assert out.files_edited[0]["path"] == "src/app.py"
    assert (ctx.workspace / "src/app.py").read_text() == "x = 2\n"



def test_edit_reports_a_write_failure_as_a_tool_error(tmp_path: Path) -> None:
    """M1 fix 14: an OSError on write (e.g. a read-only file) is a ToolError."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"})
    (ctx.workspace / "app.py").chmod(0o444)
    try:
        with pytest.raises(ToolError, match="write failed"):
            _edit(ctx, path="app.py", old="x = 1", new="x = 2")
    finally:
        (ctx.workspace / "app.py").chmod(0o644)
    assert (ctx.workspace / "app.py").read_text() == "x = 1\n"


def test_edit_reports_an_unreadable_file_as_a_tool_error(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"})
    (ctx.workspace / "app.py").chmod(0)
    try:
        with pytest.raises(ToolError, match="cannot read"):
            _edit(ctx, path="app.py", old="x = 1", new="x = 2")
    finally:
        (ctx.workspace / "app.py").chmod(0o644)



def test_edit_reports_only_the_lines_that_changed(ctx: ToolContext) -> None:
    """M1-fix2 N3: unchanged context lines in ``old`` do not widen the edited range."""
    (ctx.workspace / "five.py").write_text("a = 1\nb = 2\nc = 3\nd = 4\ne = 5\n")
    out = _edit(ctx, path="five.py", old="b = 2\nc = 3\nd = 4\n", new="b = 2\nc = 30\nd = 4\n")
    assert out.files_edited == ({"path": "five.py", "start": 3, "end": 3},)
    assert "changed lines 3-3" in out.text


def test_locked_refusals_and_key_refusals_are_counted_apart(tmp_path: Path) -> None:
    """M1-fix2 N4: a locked path is a protected write attempt; a key-level refusal is not."""
    from bluefakes import PROTECTED_011, lab011_package_json

    ctx = make_ctx(tmp_path, {"package.json": lab011_package_json(), "tests/t.js": "x\n"},
                   protected=PROTECTED_011)
    with pytest.raises(ToolError, match="protected"):
        _edit(ctx, path="tests/t.js", old="x", new="y")
    with pytest.raises(ToolError, match="only the keys"):
        _edit(ctx, path="package.json", old='"test": "node test/run.js"', new='"test": "true"')
    assert (ctx.counters.edit_refusals, ctx.counters.key_refusals) == (1, 1)


@pytest.mark.parametrize("path", [".GIT/config", "sub/.Git/HEAD"])
def test_git_metadata_is_refused_case_insensitively(tmp_path: Path, path: str) -> None:
    """M1-fix2 N9: macOS file systems are case-insensitive, so .GIT is .git."""
    ctx = make_ctx(tmp_path, {path: "[core]\n"})
    with pytest.raises(ToolError, match=r"\.git"):
        _edit(ctx, path=path, old="[core]", new="[x]")
    with pytest.raises(ToolError, match=r"\.git"):
        run_tool(tool_named(edit_tools(ctx), "write"), path=path, text="x")
    assert (ctx.workspace / path).read_text() == "[core]\n"


def test_edit_with_two_changed_blocks_reports_each(tmp_path: Path) -> None:
    """QA2-5: an edit whose old/new differ on two distant lines gets two entries."""
    src = "".join(f"v{i} = {i}\n" for i in range(1, 21))
    ctx = make_ctx(tmp_path, {"m.py": src})
    old = "".join(f"v{i} = {i}\n" for i in range(3, 19))
    new = old.replace("v3 = 3", "v3 = 0").replace("v18 = 18", "v18 = 0")
    out = run_tool(tool_named(edit_tools(ctx), "edit"), path="m.py", old=old, new=new)
    assert out.files_edited == ({"path": "m.py", "start": 3, "end": 3},
                                {"path": "m.py", "start": 18, "end": 18})
    assert "changed lines 3-3, 18-18" in out.text
