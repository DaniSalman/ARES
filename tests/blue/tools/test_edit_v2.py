"""No-op edit and write rejection in front of the frozen tools (task 2.4, design §4.5)."""

from __future__ import annotations

from pathlib import Path

import pytest
from v2fakes import failing, make_rig

from ares.eval.blue.protocol import ProtectedPath

APP = "def get(doc, user):\n    return doc\n"
FILES = {"app.py": APP, "crlf.txt": "one\r\ntwo\r\n", "tests/test_app.py": "def test_a(): pass\n"}
NOOP = "error: no-op edit: the file would not change. The held diff already touches: "


def test_old_equal_to_new_is_refused_as_a_no_op_with_no_counters(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    out = rig.call("edit", path="app.py", old="return doc", new="return doc")
    assert out == NOOP + "nothing yet. Change something, or submit."
    assert (rig.ctx.workspace / "app.py").read_text() == APP
    assert (rig.ctx.counters.edit_refusals, rig.ctx.counters.key_refusals) == (0, 0)
    assert rig.diag.noop_edits_rejected == 1
    assert rig.ctx.meter.usage.tool_calls == 1  # charged as a call


def test_a_byte_identical_write_is_refused(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    assert rig.call("write", path="app.py", text=APP).startswith(NOOP)
    assert rig.diag.noop_edits_rejected == 1 and rig.ctx.counters.edit_refusals == 0
    assert (rig.ctx.workspace / "app.py").read_bytes() == APP.encode()


def test_a_crlf_file_is_compared_byte_for_byte(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    assert rig.call("edit", path="crlf.txt", old="one\n", new="one\n").startswith(NOOP)
    assert rig.call("write", path="crlf.txt", text="one\r\ntwo\r\n").startswith(NOOP)
    # an LF rewrite of a CRLF file changes its bytes: a real write, not a no-op
    assert rig.call("write", path="crlf.txt", text="one\ntwo\n").startswith("overwrote")
    assert rig.diag.noop_edits_rejected == 2


def test_a_real_edit_behaves_exactly_as_the_frozen_tool(tmp_path: Path) -> None:
    guarded = make_rig(tmp_path / "a", FILES)
    frozen = make_rig(tmp_path / "b", FILES, guard_on=False)
    args = {"path": "app.py", "old": "return doc", "new": "return None"}
    assert guarded.call("edit", **args) == frozen.call("edit", **args)
    assert (guarded.ctx.workspace / "app.py").read_text() == (
        frozen.ctx.workspace / "app.py").read_text()
    for kw in ({"path": "app.py", "old": "absent", "new": "y"},
               {"path": "nope.py", "old": "a", "new": "b"}):
        assert guarded.call("edit", **kw) == frozen.call("edit", **kw)  # frozen errors stand
    assert guarded.call("write", path="n.py", text="z\n") == frozen.call(
        "write", path="n.py", text="z\n")


def test_a_real_change_to_a_protected_path_is_the_frozen_refusal(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, protected=(ProtectedPath(path="tests"),))
    out = rig.call("edit", path="tests/test_app.py", old="pass", new="return")
    assert out.startswith("error: refused: tests/test_app.py is protected")
    assert rig.ctx.counters.edit_refusals == 1  # counted, as for every arm
    assert rig.diag.noop_edits_rejected == 0


def test_a_no_op_on_a_protected_path_is_not_a_protected_write_attempt(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, protected=(ProtectedPath(path="tests"),))
    assert rig.call("edit", path="tests/test_app.py", old="pass", new="pass").startswith(NOOP)
    assert rig.call("write", path="tests/test_app.py", text="def test_a(): pass\n").startswith(NOOP)
    assert (rig.ctx.counters.edit_refusals, rig.ctx.counters.key_refusals) == (0, 0)


def test_the_message_names_the_files_and_line_counts_the_held_diff_touches(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    rig.call("edit", path="app.py", old="return doc", new="return None")
    rig.call("write", path="new.py", text="a\nb\n")
    msg = rig.call("edit", path="app.py", old="return None", new="return None")
    assert msg.startswith(NOOP) and "app.py (+1/-1)" in msg and "new.py (+2/-0)" in msg
    assert msg.endswith("Change something, or submit.")


def test_a_no_op_does_not_advance_the_guard_epoch(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, replies={"make test": failing(secs=5.0)})
    rig.call("shell", cmd="make test")
    rig.call("shell", cmd="make test")                                    # the repeat is counted
    rig.call("edit", path="app.py", old="return doc", new="return doc")  # no-op
    rig.call("write", path="app.py", text=APP)                           # no-op
    assert "Same failure" in rig.call("shell", cmd="make test")           # memory intact
    assert rig.call("edit", path="app.py", old="return doc", new="return 1").startswith("edited")
    assert rig.call("shell", cmd="make test").startswith("exit code 1")   # a real edit resets


def test_paths_the_frozen_tool_refuses_for_confinement_keep_its_message(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    escape = rig.call("edit", path="../outside.txt", old="a", new="a")
    assert "outside the workspace" in escape and "no-op" not in escape
    git = rig.call("edit", path="x/.git/config", old="a", new="a")
    assert "no-op" not in git
    assert rig.diag.noop_edits_rejected == 0


def test_creating_a_file_and_writing_over_a_directory_are_not_no_ops(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    assert rig.call("write", path="empty.txt", text="").startswith("created")
    assert rig.call("write", path="empty.txt", text="").startswith(NOOP)  # now identical
    assert "is a directory" in rig.call("write", path="tests", text="x")


def test_an_internal_error_in_the_check_falls_through_to_the_frozen_tool(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import ares.blue.tools.edit_v2 as mod

    def boom(*_a: object) -> bool:
        raise RuntimeError("bug")

    monkeypatch.setattr(mod, "_is_noop", boom)
    rig = make_rig(tmp_path, FILES)
    out = rig.call("edit", path="app.py", old="return doc", new="return doc")
    assert "old and new are identical" in out  # the frozen tool's own message
    assert rig.diag.guard["internal_errors"] == 1 and rig.diag.noop_edits_rejected == 0


def test_wrapped_edit_tools_keep_name_kind_and_schema(tmp_path: Path) -> None:
    on = make_rig(tmp_path / "a", FILES)
    off = make_rig(tmp_path / "b", FILES, guard_on=False)
    for name in ("edit", "write"):
        assert on.tools[name].schema() == off.tools[name].schema()
        assert on.tools[name].kind == off.tools[name].kind
