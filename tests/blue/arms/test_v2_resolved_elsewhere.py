"""The verified ``resolved_elsewhere`` of ``ares-blue-v2-sweep`` (task 5.3): the cited changed
line must lie in a changed hunk AND be related to the hit in the code graph; free text alone
never discharges a hit. Scripted FakeLLM; no model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from bluefakes import calls, say
from v2kit import SUBMIT_REPORT, custom_task, entry, line_of, make_deps, v2cfg

from ares.blue.arms.v2_sweep import V2SweepArm
from ares.blue.config import V2Config
from ares.blue.loop import FakeLLM

ROUTES_PY = '''from flask import Blueprint, request
from flask_login import login_required

from .guards import require_owner
from .services import load_item, save_item

bp = Blueprint("items", __name__)


@bp.route("/a/<int:i>", methods=["PUT"])
@login_required
def update_a(i):
    item = load_item(i)
    title = request.json["title"]
    other = 1
    other = 2
    other = 3
    other = 4
    other = 5
    other = 6
    item.title = title
    save_item(item)
    return "ok"


@bp.route("/b/<int:i>", methods=["PUT"])
@require_owner
def update_b(i):
    item = load_item(i)
    item.title = request.json["title"]
    save_item(item)
    return "ok"
'''
SERVICES_PY = '''from .db import session
from .models import Item


def load_item(item_id):
    return session.query(Item).get(item_id)


def save_item(item):
    session.add(item)
    session.commit()
'''
GUARDS_PY = '''from functools import wraps

from flask import abort


def require_owner(fn):
    @wraps(fn)
    def wrapper(i):
        return fn(i)

    return wrapper
'''
UNRELATED_PY = "def unrelated():\n    value = 1\n    return value\n"
LEGACY_RB = "item = Item.find(params[:id])  # load_item(i) in the old code\n"
FILES = {"routes.py": ROUTES_PY, "services.py": SERVICES_PY, "guards.py": GUARDS_PY,
         "unrelated.py": UNRELATED_PY, "legacy.rb": LEGACY_RB,
         "tests/test_x.py": "def test_x():\n    assert 1\n"}

HIT_A = line_of(ROUTES_PY, "item = load_item(i)", 1)  # in update_a
HIT_B = line_of(ROUTES_PY, "item = load_item(i)", 2)  # in update_b
QUERY = ("sweep_query", {"regex": r"load_item\(i\)", "glob": "*"})

EDIT_SERVICE = ("edit", {"path": "services.py",
                         "old": "    return session.query(Item).get(item_id)\n",
                         "new": "    item = session.query(Item).get(item_id)\n"
                                "    if item.owner_id != 1:\n        abort(403)\n"
                                "    return item\n"})
BY_SERVICE = f"services.py:{line_of(SERVICES_PY, 'return session.query', 1) + 1}"  # the new `if`
EDIT_GUARD = ("edit", {"path": "guards.py", "old": "        return fn(i)\n",
                       "new": "        abort(403)\n        return fn(i)\n"})
BY_GUARD = f"guards.py:{line_of(GUARDS_PY, 'return fn(i)')}"
EDIT_UNRELATED = ("edit", {"path": "unrelated.py", "old": "    value = 1\n",
                           "new": "    value = 2\n"})
BY_UNRELATED = "unrelated.py:2"
EDIT_NEAR = ("edit", {"path": "routes.py", "old": "    other = 2\n", "new": "    other = 9\n"})


def resolution(hit_line: int, by: str, hit_file: str = "routes.py", why: str = "it is shared"
               ) -> dict[str, Any]:
    return {"resolved_elsewhere": [{"hit": f"{hit_file}:{hit_line}", "by": by,
                                    "justification": why}]}


def run(tmp: Path, edits: list[Any], patch_args: dict[str, Any], *, triage_hits: tuple[int, ...]
        = (HIT_A,), cfg: V2Config | None = None) -> tuple[Any, FakeLLM, list[str]]:
    task = custom_task(tmp, FILES)
    tri = {"triage": [entry(n, "same-bug") if n in triage_hits else entry(n, "safe")
                      for n in (HIT_A, HIT_B)]}
    llm = FakeLLM([calls(ANALYZE_ROUTES), calls(QUERY), calls(("finish_sweep", tri)),
                   *[calls(e) for e in edits], calls(("finish_patch", patch_args)),
                   calls(SUBMIT_REPORT), say(), say(), say()])
    res = V2SweepArm(make_deps(llm, tmp), cfg or v2cfg("ares-blue-v2-sweep")).remediate(task)
    patch_result = next(m for m in llm.calls[-1][0] if m["role"] == "tool"
                        and m["name"] == "finish_patch")["content"]
    return res, llm, [patch_result]


ANALYZE_ROUTES = ("finish_analysis", {
    "sink_hypotheses": [{"file": "routes.py", "symbol": "update_a", "evidence": "no check"}],
    "invariant": "owner only", "pattern": "load_item without an owner check"})


def accepted(msg: str) -> bool:
    return msg.startswith("patch artefact recorded")


def _notes(res: Any, title: str) -> Any:
    note = next(n for n in res.harness_notes if n.startswith(f"[ARES {title}]"))
    return json.loads(note.split("\n", 1)[1])


def test_a_shared_helper_fix_is_accepted(tmp_path: Path) -> None:
    res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE], resolution(HIT_A, BY_SERVICE))
    assert accepted(msg), msg
    assert res.finding_verdict == "fixed"
    (rec,) = _notes(res, "sweep resolved elsewhere")
    assert rec["relation"] == "reached from the hit's handler" and rec["by"] == BY_SERVICE
    d = _notes(res, "v2 diagnostics")
    assert d["resolved_elsewhere"] == {"accepted": 1, "refused": 0}


def test_a_shared_guard_fix_is_accepted(tmp_path: Path) -> None:
    res, _llm, (msg,) = run(tmp_path, [EDIT_GUARD], resolution(HIT_B, BY_GUARD),
                            triage_hits=(HIT_B,))
    assert accepted(msg), msg
    assert _notes(res, "sweep resolved elsewhere")[0]["relation"] == "guard of the hit's route"


def test_an_unchanged_line_is_refused_and_the_message_says_so(tmp_path: Path) -> None:
    _res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE], resolution(HIT_A, "routes.py:1"))
    assert msg.startswith("error: refused: Patch cannot end yet:")
    assert "condition (a) failed: routes.py:1 is not a line in a changed hunk of the diff" in msg
    assert "patch the hit itself, or triage it `unsure` or `safe` with evidence" in msg


def test_a_changed_but_unrelated_line_is_refused_with_no_graph_relation(
        tmp_path: Path) -> None:
    res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE, EDIT_UNRELATED],
                            resolution(HIT_A, BY_UNRELATED,
                                       why="this is definitely where the bug is fixed"))
    assert "condition (b): no graph relation was found between the hit" in msg
    assert "not the same function, not reached from the hit's handler" in msg
    assert "patch the hit itself, or triage it" in msg
    assert _notes(res, "v2 diagnostics")["resolved_elsewhere"]["refused"] == 1


def test_free_text_alone_never_discharges_a_hit(tmp_path: Path) -> None:
    _res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE], {"resolved_elsewhere": []})
    assert "1 same-bug hit(s) have no changed line within 5 lines and no verified " in msg
    assert f"routes.py:{HIT_A}" in msg
    bad = {"resolved_elsewhere": [{"hit": f"routes.py:{HIT_A}", "by": "the helper in services",
                                   "justification": "very convincing paragraph " * 20}]}
    _r2, _l2, (msg2,) = run(tmp_path / "b", [EDIT_SERVICE], bad)
    assert "resolved_elsewhere.by 'the helper in services' is not a file:line" in msg2


def test_the_same_enclosing_node_is_accepted_even_beyond_the_window(tmp_path: Path) -> None:
    far = ("edit", {"path": "routes.py", "old": "    save_item(item)\n    return \"ok\"\n\n\n"
                                                "@bp.route(\"/b",
                    "new": "    save_item(item)\n    audit = 1\n    return \"ok\"\n\n\n"
                           "@bp.route(\"/b"})
    by = f"routes.py:{line_of(ROUTES_PY, 'save_item(item)', 1) + 1}"  # the inserted line
    res, _llm, (msg,) = run(tmp_path, [far], resolution(HIT_A, by))
    # the inserted line is 7 lines below the hit: outside the +-5 window, inside update_a
    assert accepted(msg), msg
    assert _notes(res, "sweep resolved elsewhere")[0]["relation"] == "same enclosing node"


def test_an_unindexed_language_is_refused_with_the_alternatives(tmp_path: Path) -> None:
    legacy_hit = line_of(LEGACY_RB, "load_item(i)")
    task_files = FILES
    assert task_files["legacy.rb"].count("load_item(i)") == 1
    task = custom_task(tmp_path, FILES)
    tri = {"triage": [{"file": "legacy.rb", "line": legacy_hit, "verdict": "same-bug",
                       "evidence": "old copy"}, entry(HIT_A, "safe"), entry(HIT_B, "safe")]}
    llm = FakeLLM([calls(ANALYZE_ROUTES), calls(QUERY), calls(("finish_sweep", tri)),
                   calls(EDIT_SERVICE),
                   calls(("finish_patch", resolution(legacy_hit, BY_SERVICE, "legacy.rb"))),
                   say(), say(), say()])
    V2SweepArm(make_deps(llm, tmp_path), v2cfg("ares-blue-v2-sweep")).remediate(task)
    msg = next(m for m in llm.calls[-1][0] if m["role"] == "tool"
               and m["name"] == "finish_patch")["content"]
    assert "condition (b) cannot be verified: the language of legacy.rb is not indexed" in msg
    assert "patch the hit itself, or triage it `unsure` or `safe` with evidence" in msg


def test_a_partial_graph_refuses_the_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                           ) -> None:
    from ares.blue.tools.code_graph.build import CodeGraph, Limits

    orig = CodeGraph.__init__
    monkeypatch.setattr(CodeGraph, "__init__", lambda self, ctx, **kw: orig(
        self, ctx, **{**kw, "limits": Limits(max_files=3)}))
    _res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE], resolution(HIT_A, BY_SERVICE))
    assert "condition (b) cannot be verified: the code graph is partial" in msg
    assert "patch the hit itself, or triage it" in msg


def test_an_unavailable_graph_refuses_the_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                                ) -> None:
    from ares.blue.tools.code_graph import build as build_mod

    def boom(_parts: object) -> None:
        raise RuntimeError("forced")

    monkeypatch.setattr(build_mod, "link", boom)
    _res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE], resolution(HIT_A, BY_SERVICE))
    assert "condition (b) cannot be verified: the code graph is unavailable" in msg


def test_a_change_near_the_hit_needs_no_resolution_and_a_missing_file_is_refused(
        tmp_path: Path) -> None:
    res, _llm, (msg,) = run(tmp_path, [EDIT_NEAR], {})
    assert accepted(msg), msg  # a changed line within five lines of the hit discharges it
    _r, _l, (msg2,) = run(tmp_path / "b", [EDIT_SERVICE], resolution(HIT_A, "nowhere.py:3"))
    assert "condition (a) failed: nowhere.py is not an existing file" in msg2
    assert res.finding_verdict == "fixed"


def test_a_hit_that_is_not_an_unpatched_same_bug_hit_is_named(tmp_path: Path) -> None:
    _res, _llm, (msg,) = run(tmp_path, [EDIT_SERVICE],
                             resolution(HIT_B, BY_SERVICE), triage_hits=(HIT_A,))
    assert f"routes.py:{HIT_B} is not an unpatched same-bug hit" in msg
    assert f"routes.py:{HIT_A}" in msg  # and the real unpatched one is listed in the same message


# --- the cited line must be a REAL code change (not a comment, not a context line) -------------

SERVICE_LINES = SERVICES_PY.splitlines()
LOAD_ITEM_RETURN = line_of(SERVICES_PY, "return session.query", 1)


def _service_edit(new: str) -> tuple[str, dict[str, str]]:
    return ("edit", {"path": "services.py", "old": "    return session.query(Item).get(item_id)\n",
                     "new": new})


def test_a_comment_only_edit_does_not_discharge_a_hit(tmp_path: Path) -> None:
    edit = _service_edit("    # every caller is checked here\n"
                         "    return session.query(Item).get(item_id)\n")
    by = f"services.py:{LOAD_ITEM_RETURN}"  # the inserted comment line
    _res, _llm, (msg,) = run(tmp_path, [edit], resolution(HIT_A, by))
    assert "condition (a) failed: " + by + " is a comment, blank or whitespace-only change" in msg
    assert "patch the hit itself, or triage it `unsure` or `safe` with evidence" in msg


def test_a_trailing_comment_or_reindent_edit_is_not_a_code_change(tmp_path: Path) -> None:
    for name, new in (("trail", "    return session.query(Item).get(item_id)  # checked\n"),
                      ("indent", "        return session.query(Item).get(item_id)\n")):
        _res, _llm, (msg,) = run(tmp_path / name, [_service_edit(new)],
                                 resolution(HIT_A, f"services.py:{LOAD_ITEM_RETURN}"))
        assert "is a comment, blank or whitespace-only change, not a code change" in msg, name


def test_a_context_line_of_a_changed_hunk_does_not_discharge_a_hit(tmp_path: Path) -> None:
    """The line is inside the hunk and the graph relates it to the hit (same function chain):
    before, that was enough. An unchanged line is not a fix."""
    for line, label in ((LOAD_ITEM_RETURN - 1, "the def line above the change"),
                        (LOAD_ITEM_RETURN + 4, "a line below the change")):
        _res, _llm, (msg,) = run(tmp_path / label.split()[1], [EDIT_SERVICE],
                                 resolution(HIT_A, f"services.py:{line}"))
        assert "is an unchanged context line of a changed hunk, not a changed line" in msg, label
        assert not accepted(msg)


def test_the_real_code_edit_next_to_a_comment_is_still_accepted(tmp_path: Path) -> None:
    edit = _service_edit("    # owner check\n    item = session.query(Item).get(item_id)\n"
                         "    if item.owner_id != 1:\n        abort(403)\n    return item\n")
    by = f"services.py:{LOAD_ITEM_RETURN + 2}"  # the new `if`
    res, _llm, (msg,) = run(tmp_path, [edit], resolution(HIT_A, by))
    assert accepted(msg), msg
    assert res.finding_verdict == "fixed"
    # citing the comment line of the same hunk is not
    comment = f"services.py:{LOAD_ITEM_RETURN}"
    _r, _l, (msg2,) = run(tmp_path / "c", [edit], resolution(HIT_A, comment))
    assert "is a comment, blank or whitespace-only change" in msg2


def test_an_edit_of_only_a_string_literal_does_not_discharge_a_hit(tmp_path: Path) -> None:
    """QA round 2 (low): the Blueprint's name is a string; changing it is not a code change."""
    edit = ("edit", {"path": "routes.py", "old": 'Blueprint("items"', "new": 'Blueprint("things"'})
    by = f"routes.py:{line_of(ROUTES_PY, 'Blueprint(')}"
    _res, _llm, (msg,) = run(tmp_path, [edit], resolution(HIT_A, by))
    assert f"condition (a) failed: {by} is a comment, blank or whitespace-only change" in msg
    assert "string literal" in msg and not accepted(msg)


# --- the classifier on its own --------------------------------------------------------------

DIFF = """\
diff --git a/m.py b/m.py
--- a/m.py
+++ b/m.py
@@ -1,6 +1,8 @@
 import os
+# a new comment
 def f(x):
-    return x
+    y = x + 1
+    return y
 def g():
     pass
 def h():
@@ -20,3 +22,3 @@
 a = 1
-b = 2  # old
+b = 2  # new
 c = 3
"""


@pytest.mark.parametrize("path,line,kind", [
    ("m.py", 2, "comment"),   # an added comment line
    ("m.py", 4, "code"),      # added code
    ("m.py", 5, "code"),
    ("m.py", 1, "context"), ("m.py", 3, "context"), ("m.py", 7, "context"),
    ("m.py", 23, "comment"),  # a changed trailing comment only
    ("m.py", 22, "context"), ("m.py", 99, "none"), ("other.py", 4, "none"),
])
def test_changed_line_kind(path: str, line: int, kind: str) -> None:
    from ares.blue.arms.v2_sweep import changed_line_kind

    assert changed_line_kind(DIFF, path, line) == kind


def test_a_deleted_line_of_code_counts_by_its_old_number_and_a_new_file_by_its_lines() -> None:
    from ares.blue.arms.v2_sweep import changed_line_kind

    gone = "--- a/s.py\n+++ b/s.py\n@@ -3,4 +3,2 @@\n a = 1\n b = 2\n-check(user)\n-return 1\n"
    assert changed_line_kind(gone, "s.py", 5) == "code"  # old number of a removed line of code
    # an old number that is also an unchanged line of the edited file is read as context
    shifted = "--- a/s.py\n+++ b/s.py\n@@ -3,4 +3,3 @@\n a = 1\n-check(user)\n b = 2\n c = 3\n"
    assert changed_line_kind(shifted, "s.py", 4) == "context"
    new = "--- /dev/null\n+++ b/n.py\n@@ -0,0 +1,2 @@\n+def k():\n+    return 1\n"
    assert changed_line_kind(new, "n.py", 2) == "code"
    assert changed_line_kind(new, "n.py", 3) == "none"
    removed = "--- a/d.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-x = 1\n-y = 2\n"
    assert changed_line_kind(removed, "d.py", 1) == "code"
    assert changed_line_kind("", "m.py", 1) == "none"


# --- QA round 2 (2026-11-29): reordering, an unspaced trailing comment ----------------------


def _kind(body: str, line: int, path: str = "app.py", new_text: str | None = None) -> str:
    from ares.blue.arms.v2_sweep import changed_line_kind

    n_old = sum(1 for ln in body.splitlines() if ln[:1] in " -")
    n_new = sum(1 for ln in body.splitlines() if ln[:1] in " +")
    return changed_line_kind(
        f"--- a/{path}\n+++ b/{path}\n@@ -1,{n_old} +1,{n_new} @@\n{body}\n", path, line,
        new_text)


def test_moving_an_authorization_before_the_load_is_a_code_change() -> None:
    """The same lines in another order are not "no code change": order is the fix."""
    body = "-    item = load(item_id)\n-    authorize(user, item_id)\n" \
           "+    authorize(user, item_id)\n+    item = load(item_id)\n y = 2"
    assert _kind(body, 1) == "code"


@pytest.mark.parametrize(("path", "tail"), [
    ("app.py", "  #fix"), ("app.py", " #fix"), ("app.js", "  // fix"), ("app.js", "  //fix"),
    ("app.js", "  /* fix */"), ("app.cs", "  //fix"), ("app.unknown", "  //fix")])
def test_a_trailing_comment_with_no_space_after_the_marker_is_not_a_code_change(
        path: str, tail: str) -> None:
    body = f" def f():\n-    return doc\n+    return doc{tail}\n y = 2"
    assert _kind(body, 2, path) == "comment"


def test_a_url_in_a_string_is_not_a_trailing_comment() -> None:
    """`//` inside a literal does not start a comment: a real change after the URL on the same
    line is code (the string-only edit is a separate rule, below)."""
    body = (' def f():\n-    u = "http://a.example/x" + token\n'
            '+    u = "http://a.example/x" + other\n y = 2')
    for path in ("app.py", "app.js", "app.unknown"):
        assert _kind(body, 2, path) == "code", path
