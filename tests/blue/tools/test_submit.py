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
    result = remediation_result(ctx, sub, usage=ctx.meter.usage)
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
                   budget=Budget(max_tokens=1000, max_tool_calls=1, max_wall_s=60))
    out = _loop(ctx, [calls(("edit", {"path": "app.py", "old": "x = 1", "new": "x = 2"})),
                      calls(("submit", _submit_args()))]).run("sys", [], ["edit"])
    assert out.stopped_by == "budget" and out.exit_data is None
    result = remediation_result(ctx, None, usage=ctx.meter.usage, budget_exhausted=True)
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
                                           ("tests", "does not exist")])
def test_emitted_tests_must_exist_inside_the_workspace(ctx: ToolContext, path: str,
                                                       msg: str) -> None:
    with pytest.raises(ToolError, match=msg):
        run_tool(submit_tool(ctx), **_submit_args(emitted_tests=[path]))


def test_emitted_tests_are_normalised(ctx: ToolContext) -> None:
    out = run_tool(submit_tool(ctx), **_submit_args(emitted_tests=["./tests/../tests/test_app.py"]))
    assert out.data.emitted_tests == ("tests/test_app.py",)


def test_failed_submit_keeps_the_run_going(ctx: ToolContext) -> None:
    blob = ctx.workspace / "blob.bin"
    blob.write_bytes(b"\xff\xfe\x00")  # tree_diff cannot render a binary change

    def remove_blob_then_submit(*_a: Any) -> Any:
        blob.unlink()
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
    result = remediation_result(ctx, None, usage=ctx.meter.usage)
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
    result = remediation_result(sample_ctx, None, usage=root.usage)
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
