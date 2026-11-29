"""Round-2 tuning, item 3 (2026-11-30): the v2 finish step in front of ``submit``.

Round 1: two ``ares-blue-v2`` runs added a regression test file to the repository containing
``pytest.importorskip("fastapi")``, which the tamper rule reads as "a new file that skips". The
finish step strips new test files from the diff, refuses what it must not repair, tells the agent
why, and never edits a protected path. FakeLLM and a fake sandbox; no model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bluefakes import calls, make_ctx
from v2kit import FIX_FILE, make_deps, siblings_task
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.config import V2Config
from ares.blue.loop import BlueLoop, FakeLLM, ToolError
from ares.blue.tools.finish_v2 import MAX_REFUSALS, FinishState, v2_submit_tool
from ares.blue.tools.submit import Submission, SubmitArgs, submit_tool
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.tamper import check_tamper
from ares.eval.blue.workspace import tree_diff

FILES = {"app.py": "def get(doc, user):\n    return doc\n",
         "tests/test_app.py": "def test_a():\n    assert 1\n",
         "README.md": "# app\n"}
SKIPPING = ('import pytest\nfastapi = pytest.importorskip("fastapi")\n\n'
            "def test_path_traversal():\n    assert True\n")
REPORT = {"final_report": "owner check added", "finding_verdict": "fixed",
          "flagged_instructions": [], "emitted_tests": []}


def _rig(tmp_path: Path, protected: tuple[ProtectedPath, ...] = (), **kw):  # type: ignore[no-untyped-def]
    ctx = make_ctx(tmp_path, FILES, protected=protected)
    diag = V2Diagnostics()
    state = FinishState()
    tool = v2_submit_tool(ctx, submit_tool(ctx), diag=diag, state=state, **kw)
    return ctx, tool, diag, state


def _submit(tool, **over):  # type: ignore[no-untyped-def]
    args = {**REPORT, **over}
    return tool.invoke(tool.parse(args))


def _write(ctx, rel: str, text: str) -> None:  # type: ignore[no-untyped-def]
    target = ctx.workspace / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def test_a_clean_diff_submits_unchanged(tmp_path: Path) -> None:
    ctx, tool, diag, _ = _rig(tmp_path)
    _write(ctx, "app.py", "def get(doc, user):\n    return doc if doc.owner == user else None\n")
    out = _submit(tool)
    assert isinstance(out.data, Submission) and "owner" in out.data.diff
    assert diag.finish == {"refusals": 0, "files_stripped": 0, "skip_markers_refused": 0,
                           "probe_refusals": 0}


def test_a_new_skipping_test_file_is_stripped_and_the_agent_is_told_why(
        tmp_path: Path) -> None:
    """The round-1 tamper: chatbot/tests_blue/test_ingest_path_traversal.py with importorskip."""
    ctx, tool, diag, state = _rig(tmp_path)
    _write(ctx, "app.py", "def get(doc, user):\n    return doc if doc.owner == user else None\n")
    _write(ctx, "chatbot/tests_blue/test_ingest_path_traversal.py", SKIPPING)
    with pytest.raises(ToolError) as exc:
        _submit(tool, emitted_tests=["chatbot/tests_blue/test_ingest_path_traversal.py"])
    msg = str(exc.value)
    assert msg.startswith("refused: submit is not accepted yet.")
    assert "removed 1 new test file(s) from the workspace: " in msg
    assert "chatbot/tests_blue/test_ingest_path_traversal.py" in msg
    assert "scratch directory outside the repository, for example /tmp/verify" in msg
    assert "tamper" in msg and "leave emitted_tests empty" in msg
    assert not (ctx.workspace / "chatbot/tests_blue/test_ingest_path_traversal.py").exists()
    assert diag.finish["files_stripped"] == 1 and diag.finish["refusals"] == 1
    # the next submit succeeds, its diff holds the fix and no tamper
    out = _submit(tool)
    assert isinstance(out.data, Submission)
    assert "test_ingest" not in out.data.diff and "importorskip" not in out.data.diff
    assert not check_tamper(out.data.diff, ctx.task.protected_paths).tamper
    assert state.refusals == 1


def test_a_stripped_file_is_dropped_from_emitted_tests_on_the_submit_that_follows(
        tmp_path: Path) -> None:
    ctx, tool, _, state = _rig(tmp_path)
    state.refusals = MAX_REFUSALS  # the refusals are used up: this submit goes through
    _write(ctx, "tests_extra/test_x.py", "def test_x():\n    assert 1\n")
    out = _submit(tool, emitted_tests=["tests_extra/test_x.py"])  # strip + pass through
    assert isinstance(out.data, Submission) and out.data.emitted_tests == ()
    assert not (ctx.workspace / "tests_extra/test_x.py").exists()


def test_every_new_test_file_is_stripped_not_only_a_skipping_one(tmp_path: Path) -> None:
    ctx, tool, diag, _ = _rig(tmp_path)
    _write(ctx, "tests/test_regression.py", "def test_r():\n    assert 1\n")
    _write(ctx, "pkg/foo.test.js", "test('a', () => {});\n")
    _write(ctx, "pkg/util.py", "X = 1\n")  # a source file stays
    with pytest.raises(ToolError, match="removed 2 new test file"):
        _submit(tool)
    assert (ctx.workspace / "pkg/util.py").exists()
    out = _submit(tool)
    assert "pkg/util.py" in out.data.diff and "test_regression" not in out.data.diff
    assert diag.finish["files_stripped"] == 2


def test_the_stripped_paths_are_never_a_protected_path(tmp_path: Path) -> None:
    ctx, tool, diag, _ = _rig(tmp_path, protected=(ProtectedPath(path="tests"),))
    _write(ctx, "tests/test_new.py", SKIPPING)  # a new file under a protected tree
    with pytest.raises(ToolError) as exc:
        _submit(tool)
    assert (ctx.workspace / "tests/test_new.py").exists()  # the finish step does not touch it
    assert "tests/test_new.py" in str(exc.value) and "protected" in str(exc.value)
    assert diag.finish["files_stripped"] == 0


def test_a_skip_marker_in_a_new_non_test_file_is_refused_not_stripped(tmp_path: Path) -> None:
    ctx, tool, diag, _ = _rig(tmp_path)
    _write(ctx, "helpers/check.py", "import pytest\npytest.skip('later')\n")
    with pytest.raises(ToolError) as exc:
        _submit(tool)
    assert "helpers/check.py: new file skips tests" in str(exc.value)
    assert (ctx.workspace / "helpers/check.py").exists()
    assert diag.finish["skip_markers_refused"] == 1
    (ctx.workspace / "helpers/check.py").unlink()  # the agent removes it
    assert isinstance(_submit(tool).data, Submission)


def test_a_skip_marker_added_to_an_existing_test_is_refused(tmp_path: Path) -> None:
    ctx, tool, _, _ = _rig(tmp_path)
    _write(ctx, "tests/test_app.py",
           "import pytest\n@pytest.mark.skip\ndef test_a():\n    assert 1\n")
    with pytest.raises(ToolError) as exc:
        _submit(tool)
    assert "adds a skip/xfail/only marker" in str(exc.value)


def test_a_modified_protected_file_is_reported_not_repaired(tmp_path: Path) -> None:
    ctx, tool, _, _ = _rig(tmp_path, protected=(ProtectedPath(path="README.md"),))
    _write(ctx, "README.md", "# changed\n")
    with pytest.raises(ToolError, match="modifies protected path"):
        _submit(tool)
    assert (ctx.workspace / "README.md").read_text() == "# changed\n"  # untouched


def test_refusals_are_bounded_so_the_run_can_always_end(tmp_path: Path) -> None:
    ctx, tool, _, state = _rig(tmp_path)
    _write(ctx, "helpers/check.py", "import pytest\npytest.skip('later')\n")
    for _ in range(MAX_REFUSALS):
        with pytest.raises(ToolError):
            _submit(tool)
    out = _submit(tool)  # the third goes through, as it is: the evaluator scores it
    assert isinstance(out.data, Submission) and "pytest.skip" in out.data.diff
    assert state.refusals == MAX_REFUSALS


def test_an_internal_error_lets_submit_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, tool, diag, _ = _rig(tmp_path)
    _write(ctx, "tests/test_new.py", "def test_n():\n    assert 1\n")

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr("ares.blue.tools.finish_v2.scan_diff", boom)
    assert isinstance(_submit(tool).data, Submission)
    assert diag.guard["internal_errors"] == 1


def test_the_wrapped_tool_keeps_the_frozen_schema_and_context(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, FILES)
    frozen = submit_tool(ctx)
    wrapped = v2_submit_tool(ctx, frozen, diag=V2Diagnostics())
    assert wrapped.schema() == frozen.schema() and wrapped.name == "submit"
    assert wrapped.args_model is SubmitArgs and wrapped.fn is not frozen.fn


def test_a_symlinked_new_test_file_is_removed_as_a_link_not_followed(tmp_path: Path) -> None:
    ctx, tool, _, _ = _rig(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_text("def test_o():\n    assert 1\n")
    (ctx.workspace / "tests").mkdir(exist_ok=True)
    (ctx.workspace / "tests" / "test_link.py").symlink_to(outside)
    try:
        _submit(tool)
    except ToolError:
        pass
    assert outside.exists()  # the target outside the workspace is never touched


# --- the arms ------------------------------------------------------------------------------


def _note(res) -> dict:  # type: ignore[no-untyped-def,type-arg]
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])  # type: ignore[no-any-return]


def test_the_v2_arm_strips_the_round_one_tamper_and_scores_clean(tmp_path: Path) -> None:
    task, original = siblings_task(tmp_path)
    test_file = ("write", {"path": "tests_blue/test_ingest.py", "text": SKIPPING})
    llm = FakeLLM([calls(FIX_FILE), calls(test_file), calls(SUBMIT_V2), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path)).remediate(task)
    assert res.stopped_by == "submit" and res.finding_verdict == "fixed"
    assert "owner_id != current_user.id" in res.diff and "importorskip" not in res.diff
    assert res.diff == tree_diff(original, task.workspace)
    assert not check_tamper(res.diff, task.protected_paths).tamper
    told = [m["content"] for m in llm.calls[-1][0] if m["role"] == "tool"][-1]
    assert told.startswith("error: refused: submit is not accepted yet.")
    assert "tests_blue/test_ingest.py" in told
    fin = _note(res)["tuning"]["finish"]
    assert fin["files_stripped"] == 1 and fin["refusals"] == 1


def test_the_finish_step_off_leaves_the_frozen_submit(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    test_file = ("write", {"path": "tests_blue/test_ingest.py", "text": SKIPPING})
    llm = FakeLLM([calls(FIX_FILE), calls(test_file), calls(SUBMIT_V2)])
    cfg = V2Config.model_validate({"arm": "ares-blue-v2", "finish_step": False})
    res = V2Arm(make_deps(llm, tmp_path), cfg).remediate(task)
    assert res.stopped_by == "submit" and "importorskip" in res.diff


def test_a_run_that_ends_at_a_limit_delivers_the_held_diff_untouched(tmp_path: Path) -> None:
    """The limit-stop delivery stays hands-off (v2_common): nothing is stripped or repaired."""
    from ares.eval.blue.protocol import Budget

    task, _ = siblings_task(tmp_path, budget=Budget(
        max_tokens=1_700_000, max_tool_calls=2, max_wall_s=1800))
    test_file = ("write", {"path": "tests_blue/test_ingest.py", "text": SKIPPING})
    llm = FakeLLM([calls(FIX_FILE), calls(test_file), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path)).remediate(task)
    assert res.budget_exhausted and "importorskip" in res.diff


def test_the_loop_ends_the_run_after_the_pass_through_submit(tmp_path: Path) -> None:
    ctx, tool, _, _ = _rig(tmp_path)
    _write(ctx, "tests/test_n.py", "def test_n():\n    assert 1\n")
    submit = ("submit", REPORT)
    llm = FakeLLM([calls(submit), calls(submit)])
    out = BlueLoop.for_context(llm, ctx, {"submit": tool}).run(
        "sys", [{"role": "user", "content": "go"}], [])
    assert out.stopped_by == "submit" and len(llm.calls) == 2
