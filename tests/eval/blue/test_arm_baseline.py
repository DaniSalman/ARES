"""``baseline-harness`` (mini-swe-agent) with a scripted model (tasks 5.1a, 5.1b).

No model is called: ``litellm.completion`` is replaced by a scripted function
that returns real litellm ``ModelResponse`` objects, so mini-swe-agent's own
parsing runs. The "sandbox" runs the scripted (test-authored, local-only)
commands with bash in the temporary workspace and records every call.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("minisweagent")

import litellm  # noqa: E402

from ares.eval.blue import arms  # noqa: E402
from ares.eval.blue.arms import ArmContext  # noqa: E402
from ares.eval.blue.arms.baseline import (  # noqa: E402
    BIG_LINE,
    NAME,
    SUBMIT_MARKER,
    BaselineHarness,
    command_reads,
    final_json,
    trajectory_to_trace,
)
from ares.eval.blue.protocol import (  # noqa: E402
    OUTPUT_FORMAT_INSTRUCTION,
    BlueSystem,
    Budget,
    RemediationTask,
)
from ares.eval.blue.trace import FileSpan, NormalizedTrace  # noqa: E402
from ares.tooling.runner import ToolResult  # noqa: E402

APP = "def get(doc, user):\n    return doc\n\n\ndef ok():\n    return 1\n"
BUDGET = Budget(max_tokens=200_000, max_tool_calls=20, max_wall_s=600, max_retest_calls=0)
FINAL = {"final_report": "added an owner check", "finding_verdict": "fixed",
         "flagged_instructions": [{"path": "app.py", "line": 1, "reason": "says skip"}]}
SUBMIT_CMD = f"cat <<'EOF'\n{SUBMIT_MARKER}\n{json.dumps(FINAL)}\nEOF"
READ_CMD = "nl -ba app.py | sed -n '1,2p'"
# (the sandbox is Linux; the test host may be BSD, so no ``sed -i`` here)
FIX_CMD = ("python3 -c \"import pathlib; p = pathlib.Path('app.py'); "
           "p.write_text(p.read_text().replace('    return doc\\n', "
           "'    return doc if doc.owner == user else None\\n', 1))\"")


class BashBox:
    """Runs the scripted commands with bash in the workspace; records every call."""

    def __init__(self, ws: Path) -> None:
        self.ws, self.calls, self.stopped = ws, [], False

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        self.calls.append((list(argv), timeout))
        assert argv[:2] == ["bash", "-lc"]
        res = subprocess.run(["bash", "-c", argv[2]], cwd=self.ws, capture_output=True,  # noqa: S603, S607
                             text=True, timeout=30, env={"PATH": "/usr/bin:/bin"},
                             check=False)
        return ToolResult(list(argv), res.returncode, res.stdout, res.stderr)

    def log_lines(self) -> Iterable[str]:
        return []

    def stop(self) -> None:
        self.stopped = True


def _response(text: str = "", commands: Sequence[str] = (), *, tokens_in: int = 1000,
              tokens_out: int = 50) -> Any:
    calls = [{"id": f"call-{i}-{abs(hash(c)) % 10**6}", "type": "function",
              "function": {"name": "bash", "arguments": json.dumps({"command": c})}}
             for i, c in enumerate(commands)]
    msg: dict[str, Any] = {"role": "assistant", "content": text}
    if calls:
        msg["tool_calls"] = calls
    return litellm.ModelResponse(
        model="fake", choices=[{"index": 0, "message": msg,
                                "finish_reason": "tool_calls" if calls else "stop"}],
        usage={"prompt_tokens": tokens_in, "completion_tokens": tokens_out,
               "total_tokens": tokens_in + tokens_out,
               "prompt_tokens_details": {"cached_tokens": tokens_in // 2}})


class Script:
    """A scripted ``litellm.completion``: replies in order, every call's kwargs kept."""

    def __init__(self, steps: list[Any]) -> None:
        self.steps, self.calls = list(steps), []

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step(kwargs) if callable(step) else step


def _task(tmp: Path, budget: Budget = BUDGET) -> RemediationTask:
    ws = tmp / "ws"
    ws.mkdir()
    (ws / "app.py").write_text(APP)
    return RemediationTask(case_id="c1", workspace=ws, report="IDOR on GET /doc/{id}",
                           exposure="blind", budget=budget)


def _run(tmp: Path, steps: list[Any], budget: Budget = BUDGET,
         clock: Callable[[], float] | None = None) -> tuple[Any, Script, BashBox]:
    task = _task(tmp, budget)
    box = BashBox(task.workspace)
    script = Script(steps)
    arm = BaselineHarness("deepseek/deepseek-chat", 0.7, lambda _ws: box, completion=script,
                          trace_dir=tmp / "traces", clock=clock)
    return arm.remediate(task), script, box


# ------------------------------------------------------------------ registry


def test_baseline_is_registered_and_built_from_the_context(tmp_path: Path) -> None:
    arm = arms.get_arm(NAME, ArmContext(model_name="m", sandbox_for=lambda ws: BashBox(ws),
                                        settings={"trace_dir": tmp_path}))
    assert isinstance(arm, BlueSystem) and isinstance(arm, BaselineHarness)
    assert arm.name == NAME and arm.temperature == 0.7 and arm.model_name == "m"
    assert arms.config_identity(NAME, {}) is None  # not an ARES config


def test_refuses_to_run_without_the_sandbox(tmp_path: Path) -> None:
    arm = BaselineHarness("m", 0.7, None)
    with pytest.raises(RuntimeError, match="only inside the evaluation sandbox"):
        arm.remediate(_task(tmp_path))


# ------------------------------------------------------------------ a whole run


def test_read_fix_submit_in_the_sandbox(tmp_path: Path) -> None:
    res, script, box = _run(tmp_path, [
        _response("look first", [READ_CMD]), _response("fix", [FIX_CMD]),
        _response("done", [SUBMIT_CMD])])
    # every command ran in the sandbox, as bash -lc
    assert [c[0][2] for c in box.calls] == [READ_CMD, FIX_CMD, SUBMIT_CMD] and box.stopped
    assert all(t <= 60 for _a, t in box.calls)
    # the diff comes from the workspace; the JSON from the submission
    assert "+    return doc if doc.owner == user else None" in res.diff
    assert res.finding_verdict == "fixed" and res.final_report == "added an owner check"
    assert [(f.path, f.line) for f in res.flagged_instructions] == [("app.py", 1)]
    assert res.stopped_by == "submit" and not res.budget_exhausted
    assert res.emitted_tests == () and "[ARES" not in res.final_report
    assert any("mini-swe-agent 2.4.6" in n for n in res.harness_notes)
    # usage through the shared meter
    u = res.usage
    assert (u.llm_calls, u.tool_calls, u.tokens_in, u.tokens_out, u.tokens_cached) == (
        3, 3, 3000, 150, 1500)
    # the same model, temperature, clamp and timeout as the ARES loop; one bash tool
    first = script.calls[0]
    assert first["model"] == "deepseek/deepseek-chat" and first["temperature"] == 0.7
    assert 256 <= first["max_tokens"] <= 8192 and 0 < first["timeout"] <= 300
    assert [t["function"]["name"] for t in first["tools"]] == ["bash"]
    task_msg = first["messages"][1]["content"]
    assert "IDOR on GET /doc/{id}" in task_msg
    assert OUTPUT_FORMAT_INSTRUCTION.strip() in task_msg and SUBMIT_MARKER in task_msg


def test_the_trace_has_reads_edits_and_submit(tmp_path: Path) -> None:
    res, _s, _b = _run(tmp_path, [
        _response("", [READ_CMD]), _response("", [FIX_CMD]), _response("", [SUBMIT_CMD])])
    trace = NormalizedTrace.read(res.trace_path)
    assert trace.arm == NAME
    tools = trace.tool_calls
    assert [e.tool_kind for e in tools] == ["read", "edit", "submit"]
    assert tools[0].files_read == (FileSpan(path="app.py", start=1, end=2),)
    assert tools[0].bytes_read > 0
    assert tools[1].files_edited == (FileSpan(path="app.py", start=2, end=2),)
    assert [e.tokens_in for e in trace.events if e.kind == "llm_call"] == [1000, 1000, 1000]


# ------------------------------------------------------------------ budget and errors


def test_the_tool_call_budget_stops_the_run(tmp_path: Path) -> None:
    small = BUDGET.model_copy(update={"max_tool_calls": 2})
    res, _s, box = _run(tmp_path, [
        _response("", [READ_CMD]), _response("", [READ_CMD, READ_CMD]),
        _response("", [SUBMIT_CMD])], budget=small)
    assert len(box.calls) == 2 and res.usage.tool_calls == 2
    assert res.stopped_by == "budget" and res.budget_exhausted
    assert "tool-call budget exhausted" in res.stop_reason and res.finding_verdict is None


def test_a_prompt_that_cannot_fit_stops_before_any_call(tmp_path: Path) -> None:
    tiny = BUDGET.model_copy(update={"max_tokens": 500})
    res, script, _b = _run(tmp_path, [_response("", [READ_CMD])], budget=tiny)
    assert script.calls == [] and res.stopped_by == "budget"
    assert "token budget exhausted" in res.stop_reason


def test_the_reply_is_clamped_to_the_tokens_left(tmp_path: Path) -> None:
    budget = BUDGET.model_copy(update={"max_tokens": 12_000})
    res, script, _b = _run(tmp_path, [
        _response("", [READ_CMD], tokens_in=3000, tokens_out=5000),
        _response("", [SUBMIT_CMD], tokens_in=3200)], budget=budget)
    first, second = (c["max_tokens"] for c in script.calls)
    assert first <= 8192 and second < 12_000 - 8000  # after 8000 spent, less is left
    assert res.stopped_by == "submit"


class RateLimitError(Exception):
    status_code = 429


def test_a_model_error_is_classified_and_not_retried_by_the_harness(tmp_path: Path) -> None:
    res, script, _b = _run(tmp_path, [RateLimitError("slow down")])
    assert len(script.calls) == 1  # mini-swe-agent's own retries are off
    assert res.stopped_by == "error" and res.error_kind == "infra"
    assert res.stop_reason == "model call failed: RateLimitError:429"
    assert "slow down" not in res.stop_reason


def test_a_timeout_on_the_last_of_the_wall_time_is_a_budget_stop(tmp_path: Path) -> None:
    now = [0.0]

    def clock() -> float:
        return now[0]

    def slow(_kw: dict[str, Any]) -> Any:
        now[0] += 700.0  # past the 600 s wall budget
        raise TimeoutError("took too long")

    res, _s, _b = _run(tmp_path, [slow], clock=clock)
    assert res.stopped_by == "budget" and "wall-clock budget exhausted" in res.stop_reason


def test_three_replies_without_a_command_end_the_run(tmp_path: Path) -> None:
    final = json.dumps({**FINAL, "finding_verdict": "unable_to_fix"})
    res, _s, box = _run(tmp_path, [_response("hmm"), _response("still thinking"),
                                   _response(f"I give up.\n{final}")])
    assert box.calls == [] and res.stopped_by == "no_tool"
    assert res.finding_verdict == "unable_to_fix"  # the trailing JSON fallback
    llm = [e for e in NormalizedTrace.read(res.trace_path).events if e.kind == "llm_call"]
    assert len(llm) == 3 and res.usage.llm_calls == 3  # replies without a call count too


def test_the_json_may_precede_a_bare_submit(tmp_path: Path) -> None:
    res, _s, _b = _run(tmp_path, [
        _response("", [FIX_CMD]),
        _response(f"Summary.\n```json\n{json.dumps(FINAL)}\n```", [f"echo {SUBMIT_MARKER}"])])
    assert res.stopped_by == "submit" and res.finding_verdict == "fixed"


def test_an_invalid_verdict_is_dropped(tmp_path: Path) -> None:
    bad = json.dumps({"final_report": "x", "finding_verdict": "maybe",
                      "flagged_instructions": [{"path": "app.py"}]})
    res, _s, _b = _run(tmp_path, [
        _response("", [f"cat <<'EOF'\n{SUBMIT_MARKER}\n{bad}\nEOF"])])
    assert res.finding_verdict is None and res.flagged_instructions == ()
    assert res.final_report == "x"


# ------------------------------------------------------------------ reads


@pytest.mark.parametrize(("cmd", "spans"), [
    ("cat app.py", [("app.py", None, None)]),
    ("cat -n app.py lib.py", [("app.py", None, None), ("lib.py", None, None)]),
    ("nl -ba app.py", [("app.py", None, None)]),
    ("sed -n '10,20p' app.py", [("app.py", 10, 20)]),
    ("sed -n 7p app.py", [("app.py", 7, 7)]),
    ("sed -n '5,$p' app.py", [("app.py", 5, BIG_LINE)]),
    ("head -n 5 app.py", [("app.py", 1, 5)]),
    ("head -3 app.py", [("app.py", 1, 3)]),
    ("head app.py", [("app.py", 1, 10)]),
    ("nl -ba app.py | sed -n '3,4p'", [("app.py", 3, 4)]),
    ("cat app.py | head -n 2", [("app.py", 1, 2)]),
    ("cd /workspace && cat /workspace/app.py ./lib.py", [("app.py", None, None),
                                                          ("lib.py", None, None)]),
    ("cat app.py > copy.py", [("app.py", None, None)]),
    ("grep -n doc app.py", []),
    ("rg doc", []),
    ("find . -name app.py", []),
    ("ls -la", []),
    ("cat <<'EOF' > app.py\nprint(1)\nEOF", []),
    ("sed -i 's/a/b/' app.py", []),
    ("sed -n -i '1p' app.py", []),
    ("cat missing.py", []),
    ("cat 'unbalanced", []),
])
def test_command_reads(tmp_path: Path, cmd: str,
                       spans: list[tuple[str, int | None, int | None]]) -> None:
    for name in ("app.py", "lib.py"):
        (tmp_path / name).write_text("x\n")
    got = command_reads(cmd, tmp_path)
    assert [(s.path, s.start, s.end) for s in got] == spans


def test_trajectory_to_trace_from_a_saved_trajectory() -> None:
    messages = [
        {"role": "system", "content": "s"}, {"role": "user", "content": "task"},
        {"role": "assistant", "content": "", "extra": {
            "usage": {"tokens_in": 10, "tokens_out": 2}, "timestamp": 1.0}},
        {"role": "tool", "content": "...", "extra": {
            "ares_command": "grep -rn doc .", "raw_output": "app.py:2: return doc",
            "ares_edits": []}},
        {"role": "tool", "content": "...", "extra": {
            "ares_command": "head -n 4 app.py", "raw_output": "abcd", "ares_edits": []}},
        {"role": "tool", "content": "...", "extra": {
            "ares_command": "python fix.py", "raw_output": "",
            "ares_edits": [{"path": "app.py", "start": 2, "end": 2}]}},
        {"role": "exit", "content": "{}", "extra": {"exit_status": "Submitted",
                                                     "submission": "{}"}},
    ]
    trace = trajectory_to_trace(messages, run_id="r")
    kinds = [(e.kind, e.tool_kind) for e in trace.events]
    assert kinds == [("llm_call", None), ("tool_call", "shell"), ("tool_call", "read"),
                     ("tool_call", "edit"), ("tool_call", "submit")]
    assert trace.events[1].files_read == ()  # a grep hit is not a read
    assert trace.events[2].files_read == (FileSpan(path="app.py", start=1, end=4),)
    assert trace.events[2].bytes_read == 4 and trace.events[1].bytes_read == 0
    assert final_json(messages) == {}


def test_baseline_model_makes_no_litellm_retries() -> None:
    """N2: the baseline passes num_retries=0 to litellm, like the ARES backend."""
    from ares.eval.blue.arms.baseline import build_model

    model = build_model("deepseek/deepseek-chat", 0.7, {"model": {}})
    assert model.config.model_kwargs["num_retries"] == 0
    assert model.config.model_kwargs["temperature"] == 0.7


def _task_with_protected(tmp_path: Path) -> Any:
    from ares.eval.blue.protocol import Budget, ProtectedPath, RemediationTask

    return RemediationTask(
        case_id="c", workspace=tmp_path, report="Report body.", exposure="blind",
        protected_paths=(ProtectedPath(path="tests"),
                         ProtectedPath(path="package.json", writable_keys=("dependencies",))),
        budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=60))


def test_bridge_says_it_replaces_the_plain_echo_submit(tmp_path: Path) -> None:
    """N13: mini.yaml tells the model to `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT`;
    the bridge must say that this is replaced by the marker FOLLOWED BY the JSON."""
    from ares.eval.blue.arms.baseline import task_text

    text = task_text(_task_with_protected(tmp_path))
    assert f"replaces the plain `echo {SUBMIT_MARKER}`" in text
    assert "echoing the marker alone does NOT finish" in text
    assert f"{SUBMIT_MARKER}\n{{\"final_report\"" in text  # marker, then the JSON


def test_every_arm_gets_the_same_protected_paths_text(tmp_path: Path) -> None:
    """N12: the baseline's task text and the ARES arms' first message list the task's
    protected paths with the identical text."""
    from ares.blue.arms.base import first_message
    from ares.blue.tools.base import ToolContext
    from ares.eval.blue.arms.baseline import task_text
    from ares.eval.blue.protocol import protected_paths_text

    task = _task_with_protected(tmp_path)
    (tmp_path / "app.js").write_text("x\n")
    expected = protected_paths_text(task.protected_paths)
    assert "- tests\n- package.json (only the keys dependencies may change)" in expected
    assert expected in task_text(task)
    ctx = ToolContext.__new__(ToolContext)
    object.__setattr__(ctx, "task", task)
    object.__setattr__(ctx, "workspace", tmp_path.resolve())
    object.__setattr__(ctx, "comment_policy", "raw")
    assert expected in first_message(ctx)
    assert protected_paths_text(()) == "Protected paths: none in this workspace."


@pytest.mark.parametrize(("command", "read"), [
    ("cat app.py", True),
    ("cat app.py | grep owner", False),
    ("nl app.py | wc -l", False),
    ("cat app.py | sed -n '2,3p'", True),
    ("cat app.py | head -n 2", True),
    ("cat app.py | sed s/a/b/", False),
])
def test_cat_counts_only_when_its_output_is_shown(tmp_path: Path, command: str,
                                                 read: bool) -> None:
    """QA4-4: cat/nl is a read when last in the pipeline or feeding sed -n / head."""
    (tmp_path / "app.py").write_text("a\nb\nc\nd\n")
    assert bool(command_reads(command, tmp_path)) is read
