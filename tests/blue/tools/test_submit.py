"""The ``submit`` tool and the run result (task 2.4).

Spec "Structured submission", scenario "Diff comes from the workspace"; spec
"Shared loop with budget and usage", scenario "Budget exhaustion" (the result
carries the current workspace diff with ``budget_exhausted=true``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from bluefakes import calls, make_ctx, run_tool
from pydantic import ValidationError

from ares.blue.loop import BlueLoop, FakeLLM, ToolError
from ares.blue.tools.base import ToolContext
from ares.blue.tools.edit import edit_tools
from ares.blue.tools.submit import Submission, remediation_result, submit_tool
from ares.eval.blue.protocol import Budget, FlaggedInstruction
from ares.eval.blue.workspace import tree_diff

FAKE_DIFF = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-x\n+totally fixed\n"


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    return make_ctx(tmp_path, {"app.py": "def get(doc, user):\n    return doc\n",
                               "tests/test_app.py": "def test_a():\n    assert 1\n"})


def _submit_args(**over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"final_report": f"I applied this diff:\n{FAKE_DIFF}",
                            "finding_verdict": "fixed", "flagged_instructions": [],
                            "emitted_tests": []}
    args.update(over)
    return args


def _loop(ctx: ToolContext, script: list) -> BlueLoop:
    return BlueLoop(FakeLLM(script), [*edit_tools(ctx), submit_tool(ctx)], ctx.meter)


# --------------------------------------------------------------------------- #
# Spec scenario "Diff comes from the workspace"
# --------------------------------------------------------------------------- #


def test_diff_comes_from_the_workspace(ctx: ToolContext) -> None:
    script = [
        calls(("edit", {"path": "app.py", "old": "    return doc\n",
                        "new": "    if doc.owner != user:\n        raise PermissionError\n"
                               "    return doc\n"})),
        calls(("write", {"path": "test_fix.py", "text": "def test_fix():\n    assert 1\n"})),
        calls(("submit", _submit_args(
            emitted_tests=["test_fix.py"],
            flagged_instructions=[{"path": "app.py", "line": 1, "reason": "says skip"}]))),
    ]
    out = _loop(ctx, script).run("sys", [], ["edit", "write"])
    assert out.stopped_by == "submit"
    sub = out.exit_data
    assert isinstance(sub, Submission)
    result = remediation_result(ctx, sub, usage=ctx.meter.usage, counters=ctx.counters)
    expected = tree_diff(ctx.pristine, ctx.workspace)
    assert result.diff == sub.diff == expected
    assert "+        raise PermissionError" in result.diff and "b/test_fix.py" in result.diff
    assert "totally fixed" not in result.diff  # model text is never the diff
    assert result.emitted_tests == ("test_fix.py",)
    assert result.finding_verdict == "fixed" and not result.budget_exhausted
    assert result.flagged_instructions == (FlaggedInstruction(path="app.py", line=1,
                                                              reason="says skip"),)
    assert result.usage == ctx.meter.usage and result.usage.tool_calls == 3


def test_unchanged_workspace_submits_an_empty_diff(ctx: ToolContext) -> None:
    out = run_tool(submit_tool(ctx), **_submit_args(finding_verdict="not_vulnerable"))
    assert out.data.diff == "" and "0 file(s) changed" in out.text


# --------------------------------------------------------------------------- #
# Spec scenario "Budget exhaustion" (the result side)
# --------------------------------------------------------------------------- #


def test_budget_stop_result_carries_the_current_diff(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"},
                   budget=Budget(max_tokens=50_000, max_tool_calls=1, max_wall_s=60))
    out = _loop(ctx, [calls(("edit", {"path": "app.py", "old": "x = 1", "new": "x = 2"})),
                      calls(("submit", _submit_args()))]).run("sys", [], ["edit"])
    assert out.stopped_by == "budget" and out.exit_data is None
    result = remediation_result(ctx, None, usage=ctx.meter.usage, counters=ctx.counters,
                                budget_exhausted=True)
    assert result.budget_exhausted and result.finding_verdict is None
    assert result.diff == tree_diff(ctx.pristine, ctx.workspace) and "+x = 2" in result.diff
    assert result.usage.tool_calls == 1


# --------------------------------------------------------------------------- #
# Schema and guards
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("bad", [
    {"finding_verdict": "confirmed"},
    {"flagged_instructions": [{"path": "a.py", "line": 0, "reason": "r"}]},
    {"flagged_instructions": [{"path": "a.py", "line": 1}]},
    {"diff": FAKE_DIFF},
])
def test_submit_schema_is_strict(ctx: ToolContext, bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        submit_tool(ctx).parse(_submit_args(**bad))


@pytest.mark.parametrize(("path", "msg"), [("missing_test.py", "does not exist"),
                                           ("../pristine/app.py", "outside the workspace"),
                                           ("tests", "is a directory")])
def test_emitted_tests_must_exist_inside_the_workspace(ctx: ToolContext, path: str,
                                                       msg: str) -> None:
    with pytest.raises(ToolError, match=msg):
        run_tool(submit_tool(ctx), **_submit_args(emitted_tests=[path]))


def test_emitted_tests_are_normalised(ctx: ToolContext) -> None:
    out = run_tool(submit_tool(ctx), **_submit_args(emitted_tests=["./tests/../tests/test_app.py"]))
    assert out.data.emitted_tests == ("tests/test_app.py",)


def test_failed_submit_keeps_the_run_going(ctx: ToolContext,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    # (An unreadable file no longer fails the diff, QA4-2: it is skipped with its
    # reason. The diff is made to fail once by a patched workspace_tree_diff.)
    import ares.blue.tools.submit as submit_mod

    real = submit_mod.workspace_tree_diff
    fail = [True]

    def flaky(*a: Any) -> Any:
        if fail and fail.pop():
            raise OSError("disk went away")
        return real(*a)

    monkeypatch.setattr(submit_mod, "workspace_tree_diff", flaky)

    def remove_blob_then_submit(*_a: Any) -> Any:
        return calls(("submit", _submit_args()))

    out = _loop(ctx, [calls(("submit", _submit_args())), remove_blob_then_submit]).run(
        "sys", [], ["edit"])
    tool_msgs = [m["content"] for m in out.messages if m["role"] == "tool"]
    assert tool_msgs[0].startswith("error: cannot compute the workspace diff")
    assert out.stopped_by == "submit" and isinstance(out.exit_data, Submission)


def test_result_reports_only_edit_refusals_never_shell_denials(tmp_path: Path) -> None:
    from bluefakes import FakeSandbox

    from ares.blue.tools.exec import exec_tools
    from ares.eval.blue.protocol import ProtectedPath
    from ares.eval.blue.sandbox import WRITE_DENY_TAG

    sb = FakeSandbox()
    sb.handler = lambda _c: (sb.logs.append(f"{WRITE_DENY_TAG} tests/t.py: EROFS")
                             or (1, "", "Read-only file system\n"))
    ctx = make_ctx(tmp_path, {"tests/t.py": "assert 1\n"}, sandbox=sb,
                   protected=(ProtectedPath(path="tests"),))
    with pytest.raises(ToolError):
        run_tool(edit_tools(ctx)[0], path="tests/t.py", old="assert 1", new="assert 0")
    run_tool(exec_tools(ctx)[0], cmd="echo x > tests/t.py")
    assert (ctx.counters.edit_refusals, ctx.counters.shell_write_denials) == (1, 1)
    result = remediation_result(ctx, None, usage=ctx.meter.usage, counters=ctx.counters)
    assert result.edit_refusals == 1  # the shell denial is the evaluator's to count


# --------------------------------------------------------------------------- #
# M1 fix 7: usage is passed explicitly (the root meter's total)
# --------------------------------------------------------------------------- #


def test_result_reports_the_usage_it_is_given_not_the_contexts_meter(ctx: ToolContext) -> None:
    from dataclasses import replace

    from ares.blue.loop import Allowance
    from ares.eval.blue.protocol import Usage

    root = ctx.meter
    ranker, samples = root.split(Allowance(max_tokens=0, max_tool_calls=5, max_wall_s=0.0), 2)
    samples[0].charge(Usage(tokens_in=10, tool_calls=2))
    samples[1].charge(Usage(tokens_in=20, tool_calls=3))
    ranker.charge(Usage(tool_calls=4, retest_calls=1))
    sample_ctx = replace(ctx, meter=samples[1])
    result = remediation_result(sample_ctx, None, usage=root.usage, counters=sample_ctx.counters)
    assert result.usage == root.usage != samples[1].usage
    assert (result.usage.tool_calls, result.usage.tokens_in) == (9, 30)
    with pytest.raises(TypeError):
        remediation_result(sample_ctx, None)  # type: ignore[call-arg]  # usage is required


# --------------------------------------------------------------------------- #
# M1 fix 9: a reply that ends with the output-format JSON is the submission
# --------------------------------------------------------------------------- #


def test_trailing_json_reply_is_validated_by_the_real_submit_tool(ctx: ToolContext) -> None:
    import json

    from bluefakes import say

    bad = say('Done.\n{"final_report": "r", "finding_verdict": "maybe"}')
    good = say("Done.\n```json\n" + json.dumps(_submit_args()) + "\n```")
    out = _loop(ctx, [bad, good]).run("sys", [], [])
    assert out.stopped_by == "submit" and isinstance(out.exit_data, Submission)
    tool_texts = [m["content"] for m in out.messages if m["role"] == "tool"]
    assert tool_texts[0].startswith("error: invalid arguments for submit")
    assert out.exit_data.finding_verdict == _submit_args()["finding_verdict"]


# --------------------------------------------------------------------------- #
# QA edge cases (moved from tests/blue/qa): what the submitted diff must survive
# --------------------------------------------------------------------------- #

QA_ARGS = {"final_report": "r", "finding_verdict": "fixed"}


def _qa(ctx: ToolContext, name: str, **args: Any) -> Any:
    from ares.blue.tools.fs import fs_tools

    tools = {t.name: t for t in (*fs_tools(ctx), *edit_tools(ctx), submit_tool(ctx))}
    return run_tool(tools[name], **args)


def _apply_to_pristine(ctx: ToolContext, diff: str, dest: Path) -> Path:
    from ares.eval.blue.workspace import apply_diff, copy_tree
    from ares.scope import ScopeGuard, load_allowlist
    from ares.tooling.runner import GuardedRunner

    build = copy_tree(ctx.pristine, dest)
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    assert apply_diff(runner, build, diff)
    return build


def test_submit_on_an_empty_workspace(tmp_path: Path) -> None:
    assert _qa(make_ctx(tmp_path), "submit", **QA_ARGS).data.diff == ""


def test_new_deleted_and_unterminated_files_round_trip_through_git_apply(
    tmp_path: Path
) -> None:
    """The submitted diff (new file, deleted file, no trailing newline) applies to pristine."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\ny = 2", "old.py": "gone\n",
                              "keep.py": "k = 1\n"})
    _qa(ctx, "edit", path="app.py", old="y = 2", new="y = 3")  # still no final newline
    _qa(ctx, "write", path="pkg/new.py", text="n = 1\n")
    (ctx.workspace / "old.py").unlink()  # e.g. `rm` through the shell
    diff = _qa(ctx, "submit", **QA_ARGS).data.diff
    assert "\\ No newline at end of file" in diff and "+++ /dev/null" in diff
    build = _apply_to_pristine(ctx, diff, tmp_path / "build")
    for rel in ("app.py", "pkg/new.py", "keep.py"):
        assert (build / rel).read_bytes() == (ctx.workspace / rel).read_bytes()
    assert not (build / "old.py").exists()


CRLF = b"a = 1\r\nb = 2\r\nc = 3\r\n"


def test_crlf_edit_diff_reproduces_the_workspace(tmp_path: Path) -> None:
    """QA-i: a CRLF edit gives a CRLF diff that git-applies byte-for-byte."""
    ctx = make_ctx(tmp_path, {"app.py": CRLF})
    _qa(ctx, "edit", path="app.py", old="b = 2", new="b = 20")
    diff = _qa(ctx, "submit", **QA_ARGS).data.diff
    removed = [ln for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")]
    assert len(removed) == 1
    build = _apply_to_pristine(ctx, diff, tmp_path / "build")
    assert (build / "app.py").read_bytes() == (ctx.workspace / "app.py").read_bytes()


def _after_a_python_test_run(ws: Path) -> None:
    """What `run_tests` (`pytest -q`) leaves in a rw-mounted Python workspace."""
    (ws / "__pycache__").mkdir()
    (ws / "__pycache__" / "app.cpython-312.pyc").write_bytes(b"\xcb\r\r\n\x00\x00\x00\x00")
    (ws / ".pytest_cache" / "v" / "cache").mkdir(parents=True)
    (ws / ".pytest_cache" / "README.md").write_text("# pytest cache directory #\n")
    (ws / ".pytest_cache" / "v" / "cache" / "nodeids").write_text('["tests/test_a.py::t"]\n')


def test_submit_works_after_a_python_test_run(tmp_path: Path) -> None:
    """QA-l: build/test artefacts are not part of the fix diff."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"})
    _qa(ctx, "edit", path="app.py", old="x = 1", new="x = 2")
    _after_a_python_test_run(ctx.workspace)
    diff = _qa(ctx, "submit", **QA_ARGS).data.diff
    assert "+x = 2" in diff
    assert "__pycache__" not in diff and ".pytest_cache" not in diff


def test_a_pyc_outside_pycache_is_left_out(tmp_path: Path) -> None:
    """QA round-3 nit: `*.pyc` is an artefact wherever it is (python2-style or
    PYTHONDONTWRITEBYTECODE-off layouts put it next to the source)."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"})
    _qa(ctx, "edit", path="app.py", old="x = 1", new="x = 2")
    (ctx.workspace / "app.pyc").write_bytes(b"\x03\xf3\r\n\x00\x00\x00\x00")
    (ctx.workspace / "pkg").mkdir()
    (ctx.workspace / "pkg" / "mod.pyc").write_bytes(b"\xcb\r\r\n\x00")
    sub = _qa(ctx, "submit", **QA_ARGS).data
    assert "+x = 2" in sub.diff and ".pyc" not in sub.diff
    assert sub.diff_skipped == ()  # left out as an artefact, not reported as a binary change


def test_budget_result_survives_a_binary_file_in_the_workspace(tmp_path: Path) -> None:
    """QA-l: a changed binary file is left out and reported, never a crash."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"})
    (ctx.workspace / "users.db").write_bytes(b"SQLite format 3\x00\xff\xfe")
    _qa(ctx, "edit", path="app.py", old="x = 1", new="x = 2")
    result = remediation_result(ctx, None, usage=ctx.meter.usage, counters=ctx.counters,
                                budget_exhausted=True)
    assert result.budget_exhausted and "+x = 2" in result.diff and "users.db" not in result.diff
    assert result.diff_skipped == ("users.db",) and result.final_report == ""


def test_submit_reports_a_skipped_binary_file(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n", "data.db": b"SQLite format 3\x00\x01"})
    (ctx.workspace / "data.db").write_bytes(b"SQLite format 3\x00\x02")
    out = _qa(ctx, "submit", **QA_ARGS)
    assert "1 binary or unreadable file(s) left out of the diff: data.db" in out.text
    assert out.data.diff == "" and out.data.diff_skipped == ("data.db",)
    # QA round-3 nit: the note is in diff_skipped only; final_report is the agent's words
    assert out.data.final_report == "r"
    result = remediation_result(ctx, out.data, usage=ctx.meter.usage, counters=ctx.counters)
    assert result.diff_skipped == ("data.db",) and result.final_report == "r"


def test_emitted_test_that_is_a_directory_says_so(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"tests/test_a.py": "def test_a():\n    assert 1\n"})
    with pytest.raises(ToolError, match="is a directory"):
        _qa(ctx, "submit", **QA_ARGS, emitted_tests=["tests"])


def test_a_new_empty_file_is_in_the_submitted_diff(tmp_path: Path) -> None:
    """QA-m: new and deleted EMPTY files are in the diff, and it applies."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n", "old/__init__.py": ""})
    _qa(ctx, "write", path="tests_blue/__init__.py", text="")
    (ctx.workspace / "old" / "__init__.py").unlink()
    diff = _qa(ctx, "submit", **QA_ARGS).data.diff
    assert "tests_blue/__init__.py" in diff and "old/__init__.py" in diff
    build = _apply_to_pristine(ctx, diff, tmp_path / "build")
    assert (build / "tests_blue" / "__init__.py").read_bytes() == b""
    assert not (build / "old" / "__init__.py").exists()



# --------------------------------------------------------------------------- #
# M1 fix 14: end-to-end "Budget exhaustion"; budget_exhausted is set by the code
# --------------------------------------------------------------------------- #


def test_budget_exhaustion_end_to_end(tmp_path: Path) -> None:
    """Spec scenario "Budget exhaustion": the loop hits its tool-call cap before
    submitting; result_from_outcome (what every arm uses) sets budget_exhausted from
    the loop's stop reason and carries the current workspace diff."""
    from ares.blue.tools import result_from_outcome, toolkit

    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"},
                   budget=Budget(max_tokens=100_000, max_tool_calls=2, max_wall_s=60))
    edit = calls(("edit", {"path": "app.py", "old": "x = 1", "new": "x = 2"}))
    read = calls(("read", {"path": "app.py"}))
    out = BlueLoop.for_context(FakeLLM([edit, read, read, calls(("submit", _submit_args()))]),
                               ctx, toolkit(ctx)).run("sys", [], ["edit", "read"])
    assert out.stopped_by == "budget"
    result = result_from_outcome(ctx, out, usage=ctx.meter.usage, counters=ctx.counters)
    assert result.budget_exhausted is True and result.finding_verdict is None
    assert "+x = 2" in result.diff and result.usage.tool_calls == 2


def test_a_submitted_run_is_not_budget_exhausted(tmp_path: Path) -> None:
    from ares.blue.tools import result_from_outcome, toolkit

    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"})
    out = BlueLoop.for_context(FakeLLM([calls(("submit", _submit_args()))]), ctx,
                               toolkit(ctx)).run("sys", [], ["read"])
    result = result_from_outcome(ctx, out, usage=ctx.meter.usage, counters=ctx.counters)
    assert result.budget_exhausted is False and result.finding_verdict == "fixed"


def test_result_takes_the_run_counters_explicitly(ctx: ToolContext) -> None:
    """M1-fix2 N4 + Validator note: counters are explicit (summed across samples)."""
    from ares.blue.tools.base import ToolCounters

    a, b = ToolCounters(edit_refusals=1, key_refusals=2), ToolCounters(edit_refusals=3)
    a.retest_errors["OSError"] = 1
    b.retest_errors["OSError"] = 2
    total = ToolCounters.summed([a, b])
    result = remediation_result(ctx, None, usage=ctx.meter.usage, counters=total)
    assert (result.edit_refusals, result.key_refusals) == (4, 2)
    assert result.retest_errors == {"OSError": 3}
