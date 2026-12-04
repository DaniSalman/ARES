"""Round-3 tuning, T3.4 (2026-11-30): the no-progress nudge.

After ``after`` consecutive tool calls with no edit and no phase exit, ONE short observation is
appended to a result (never a refusal), at most ``MAX_NUDGES`` times in a run. No model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bluefakes import calls
from v2fakes import Reply, make_rig
from v2kit import FIX_FILE, make_deps, siblings_task, v2cfg
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.config import V2Config, load_v2_config
from ares.blue.loop import FakeLLM, ToolError
from ares.blue.tools.progress_nudge import MAX_NUDGES, NOTE, NudgeState, progress_nudge_tools
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import Usage

FILES = {"app.py": "x = 1\n", "other.py": "y = 2\n"}


def _rig(tmp_path: Path, after: int = 3, **kw):  # type: ignore[no-untyped-def]
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="ok\n"))
    from ares.blue.tools import toolkit

    tools = {**toolkit(rig.ctx), **rig.tools}  # the guarded shell, run_tests, edit and write
    state = NudgeState()
    wrapped = progress_nudge_tools(tools, rig.diag, after=after, guard=rig.guard, state=state, **kw)

    def call(name: str, **args):  # type: ignore[no-untyped-def]
        rig.ctx.meter.charge(Usage(tool_calls=1))
        tool = wrapped[name]
        return tool.invoke(tool.parse(args)).text

    return rig, wrapped, call, state


def test_one_observation_after_n_calls_with_no_edit_and_the_call_still_runs(
        tmp_path: Path) -> None:
    rig, _tools, call, state = _rig(tmp_path, after=3)
    assert NOTE not in call("read", path="app.py")
    assert NOTE not in call("read", path="other.py")
    third = call("read", path="app.py")
    assert "x = 1" in third  # not a refusal: the result is what the tool returns
    assert third.endswith(NOTE)
    assert rig.diag.progress_nudge["nudges"] == 1 and state.since_progress == 0
    assert NOTE not in call("read", path="app.py")  # the counter restarted


def test_the_text_asks_for_a_hypothesis_and_an_edit_and_says_nothing_of_budget_or_attacks() -> None:
    assert "what you now think the vulnerable code is and what its fix is" in NOTE
    assert "make the edit" in NOTE and "exit tool" in NOTE
    for word in ("budget", "limit", "remaining", "calls left", "probe", "attack", "exploit"):
        assert word not in NOTE.lower(), word
    assert not any(ch.isdigit() for ch in NOTE)  # no count is shown


def test_an_edit_resets_the_count(tmp_path: Path) -> None:
    rig, _tools, call, _state = _rig(tmp_path, after=3)
    call("read", path="app.py")
    call("read", path="other.py")
    call("edit", path="app.py", old="x = 1", new="x = 2")
    assert NOTE not in call("read", path="app.py")
    assert NOTE not in call("read", path="other.py")
    assert rig.diag.progress_nudge["nudges"] == 0


def test_a_shell_command_that_changes_a_file_counts_as_progress(tmp_path: Path) -> None:
    rig, _tools, call, _state = _rig(tmp_path, after=3)
    call("read", path="app.py")
    call("read", path="other.py")
    (rig.ctx.workspace / "app.py").write_text("x = 3\n")  # what a `sed -i` would have done
    call("shell", cmd="sed -i s/1/3/ app.py")
    assert NOTE not in call("read", path="app.py")
    assert rig.diag.progress_nudge["nudges"] == 0


def test_a_phase_exit_resets_the_count_and_is_never_nudged(tmp_path: Path) -> None:
    from ares.blue.loop import BlueTool
    from ares.blue.tools import toolkit

    rig = make_rig(tmp_path, FILES)
    plain = toolkit(rig.ctx)
    exit_tool = BlueTool(name="finish_analysis", kind="other", description="exit",
                         args_model=plain["read"].args_model, fn=lambda a: "done", context=rig.ctx)
    state = NudgeState()
    wrapped = progress_nudge_tools({"finish_analysis": exit_tool, "read": plain["read"]},
                                   rig.diag, after=2, guard=rig.guard, state=state)

    def read() -> str:
        return wrapped["read"].invoke(wrapped["read"].parse({"path": "app.py"})).text

    assert NOTE not in read()
    out = wrapped["finish_analysis"].invoke(wrapped["finish_analysis"].parse({"path": "app.py"}))
    assert out.text == "done" and NOTE not in out.text and state.since_progress == 0
    assert NOTE not in read()  # one call since the exit: below the threshold of two
    assert read().endswith(NOTE)  # two calls since the exit


def test_a_refused_call_counts_and_the_note_rides_the_next_result(tmp_path: Path) -> None:
    rig, _tools, call, _state = _rig(tmp_path, after=3)
    call("read", path="app.py")
    with pytest.raises(ToolError):
        call("read", path="missing.py")  # an error is a call too, and cannot carry a note
    assert call("read", path="other.py").endswith(NOTE)


def test_at_most_max_nudges_per_run(tmp_path: Path) -> None:
    rig, _tools, call, _state = _rig(tmp_path, after=2)
    noted = sum(call("read", path="app.py").endswith(NOTE) for _ in range(40))
    assert noted == MAX_NUDGES == rig.diag.progress_nudge["nudges"]


def test_off_returns_the_same_tools_and_keeps_schema_and_context(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES)
    from ares.blue.tools import toolkit

    tools = toolkit(rig.ctx)
    assert progress_nudge_tools(tools, rig.diag, after=0) is tools
    on = progress_nudge_tools(tools, rig.diag, after=5)
    for name, tool in tools.items():
        assert on[name].schema() == tool.schema() and on[name].context is tool.context
        assert on[name].name == name and on[name].fn is not tool.fn


def test_the_config_default_and_the_shipped_files() -> None:
    assert V2Config.model_validate({"arm": "ares-blue-v2"}).no_progress_nudge == 30
    for arm in ("ares-blue-v2", "ares-blue-v2-sweep"):
        cfg = load_v2_config(REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml")
        assert cfg.no_progress_nudge == 30 and cfg.compaction is False
    assert v2cfg().no_progress_nudge == 0  # the tests' own default
    with pytest.raises(ValueError):
        V2Config.model_validate({"arm": "ares-blue-v2", "no_progress_nudge": -1})


def _note(res) -> dict:  # type: ignore[no-untyped-def,type-arg]
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])  # type: ignore[no-any-return]


def test_the_v2_arm_shows_the_note_once_and_still_ends_at_submit(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    reads = [calls(("read", {"path": "routes.py", "end": 5})) for _ in range(4)]
    llm = FakeLLM([*reads, calls(FIX_FILE), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg(no_progress_nudge=3)).remediate(task)
    assert res.stopped_by == "submit"
    told = [m["content"] for m in llm.calls[-1][0] if m["role"] == "tool"]
    assert sum(NOTE in t for t in told) == 1 and NOTE in told[2]  # on the third read, only
    assert _note(res)["tuning"]["progress_nudge"] == {"nudges": 1}
