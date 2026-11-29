"""Round-2 tuning, item 4 (2026-11-30): the vulnerability CLASS is fixed at the sink, and the fix
is attacked with at least two probes of the agent's own before ``submit``.

``variant_open`` was the only failing stage of 8 of the 13 non-strict v2-sweep runs of round 1 (12
of 27 had an open variant): the patch blocked the reported input shape and left a variant. The
prompt and the Verify phase now require the class fix and the probes; ``submit`` (the finish step)
refuses ONCE until two commands of the agent's own that run code have run since its last edit.
No model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bluefakes import calls, make_ctx
from v2fakes import Reply, make_rig
from v2kit import FIX_FILE, make_deps, siblings_task, v2cfg
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v2_sweep import V2_PHASES, V2SweepArm
from ares.blue.config import V2Config, load_v2_config
from ares.blue.loop import FakeLLM, ToolError
from ares.blue.prompts import ROLE_V2, system_prompt_v2
from ares.blue.tools.finish_v2 import FinishState, v2_submit_tool
from ares.blue.tools.guard import runs_code
from ares.blue.tools.submit import Submission, submit_tool
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.cases import REPO_ROOT

P1 = "python3 /tmp/verify/probe_encoded.py"
P2 = "python3 /tmp/verify/probe_sibling_route.py"
REPORT = {"final_report": "owner check added", "finding_verdict": "fixed",
          "flagged_instructions": [], "emitted_tests": []}


# --- what counts as a probe --------------------------------------------------------------


def test_a_command_that_runs_code_is_a_probe_and_one_that_only_reads_or_writes_is_not() -> None:
    for cmd in (P1, "cd /workspace && python3 - <<'EOF'\nimport os\nEOF", "node /tmp/p.js",
                "curl -s localhost:5000/files/1", "pytest -q /tmp/verify/test_p.py",
                "bash /tmp/verify/run.sh", "PYTHONPATH=. python3 /tmp/p.py | tail -5",
                "dotnet run --project /tmp/verify/P"):
        assert runs_code(cmd), cmd
    for cmd in ("ls /tmp/verify", "cat app.py", "grep -n owner routes.py | head",
                "cat > /tmp/verify/p.py <<'EOF'\nprint(1)\nEOF", "mkdir -p /tmp/verify",
                "echo hi > /tmp/x", "git diff", "sed -n 1,20p app.py", "", "   "):
        assert not runs_code(cmd), cmd
    assert not runs_code("\x00�'")  # total: junk is not a probe


def test_the_guard_counts_commands_that_ran_since_the_last_edit(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, default=Reply(rc=0, out="blocked\n"))
    assert rig.guard.probes_since_edit == 0
    rig.call("shell", cmd="ls")
    rig.call("shell", cmd="cat > /tmp/verify/p.py <<'EOF'\nprint(1)\nEOF")
    assert rig.guard.probes_since_edit == 0  # reading and writing a script is not running it
    rig.call("shell", cmd=P1)
    assert rig.guard.probes_since_edit == 1
    rig.call("shell", cmd=P2)
    assert rig.guard.probes_since_edit == 2
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    assert rig.guard.probes_since_edit == 0  # the fix changed: earlier probes attacked the old one


def test_a_guard_answer_is_not_a_probe_that_ran(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, default=Reply(rc=0, out="blocked\n"))
    for _ in range(5):
        rig.call("shell", cmd=P1)
    assert len(rig.ran) == 2 and rig.guard.probes_since_edit == 2  # two ran, three answered


# --- the finish step ----------------------------------------------------------------------


def _finish(tmp_path: Path, *, probes: int = 2):  # type: ignore[no-untyped-def]
    rig = make_rig(tmp_path, {"app.py": "x = 1\n"}, default=Reply(rc=0, out="ok\n"))
    diag = V2Diagnostics()
    state = FinishState()
    tool = v2_submit_tool(rig.ctx, submit_tool(rig.ctx), diag=diag, guard=rig.guard,
                          probes=probes, state=state)
    return rig, tool, diag, state


def _submit(tool):  # type: ignore[no-untyped-def]
    return tool.invoke(tool.parse(dict(REPORT)))


def test_submit_is_refused_once_without_two_probes_and_then_goes_through(tmp_path: Path) -> None:
    rig, tool, diag, _ = _finish(tmp_path)
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd=P1)
    with pytest.raises(ToolError) as exc:
        _submit(tool)
    msg = str(exc.value)
    assert msg.startswith("refused: submit is not accepted yet.")
    assert "only 1 command(s) of yours that run code ran since your last edit" in msg
    assert ("at least 2 variant probes of your own in a scratch directory outside the "
            "repository") in msg
    assert "differently shaped input" in msg and "not a fix" in msg and "final_report" in msg
    assert diag.finish["probe_refusals"] == 1 and diag.finish["refusals"] == 1
    assert isinstance(_submit(tool).data, Submission)  # the same call, once more: accepted


def test_two_probes_since_the_last_edit_submit_at_once(tmp_path: Path) -> None:
    rig, tool, diag, _ = _finish(tmp_path)
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")
    rig.call("shell", cmd=P1)
    rig.call("shell", cmd=P2)
    assert isinstance(_submit(tool).data, Submission)
    assert diag.finish["refusals"] == 0


def test_probes_before_the_last_edit_do_not_count(tmp_path: Path) -> None:
    rig, tool, _, _ = _finish(tmp_path)
    rig.call("shell", cmd=P1)
    rig.call("shell", cmd=P2)
    rig.call("edit", path="app.py", old="x = 1", new="x = 2")  # the fix changed after them
    with pytest.raises(ToolError, match="only 0 command"):
        _submit(tool)


def test_the_probe_check_is_off_without_a_guard_or_with_zero(tmp_path: Path) -> None:
    rig, tool, _, _ = _finish(tmp_path, probes=0)
    assert isinstance(_submit(tool).data, Submission)
    ctx = make_ctx(tmp_path / "other", {"app.py": "x = 1\n"})
    no_guard = v2_submit_tool(ctx, submit_tool(ctx), diag=V2Diagnostics(), guard=None, probes=2)
    assert isinstance(no_guard.invoke(no_guard.parse(dict(REPORT))).data, Submission)


def test_a_diff_refusal_and_the_probe_reminder_arrive_in_one_message(tmp_path: Path) -> None:
    rig, tool, diag, _ = _finish(tmp_path)
    (rig.ctx.workspace / "tests").mkdir()
    (rig.ctx.workspace / "tests" / "test_new.py").write_text("def test_n():\n    assert 1\n")
    # the diff refusal fires first (the file is removed); the probe reminder waits for the next
    with pytest.raises(ToolError, match="removed 1 new test file"):
        _submit(tool)
    with pytest.raises(ToolError, match="variant probes"):
        _submit(tool)
    assert isinstance(_submit(tool).data, Submission)
    assert diag.finish["probe_refusals"] == 1 and diag.finish["refusals"] == 2


# --- the arms -----------------------------------------------------------------------------


def _note(res) -> dict:  # type: ignore[no-untyped-def,type-arg]
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])  # type: ignore[no-any-return]


def test_the_v2_arm_makes_the_agent_run_two_probes_before_it_can_finish(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(FIX_FILE), calls(SUBMIT_V2),  # refused: no probe yet
                   calls(("shell", {"cmd": P1})), calls(("shell", {"cmd": P2})),
                   calls(SUBMIT_V2)])
    cfg = V2Config.model_validate({"arm": "ares-blue-v2"})  # the shipped defaults: probes on
    res = V2Arm(make_deps(llm, tmp_path), cfg).remediate(task)
    assert res.stopped_by == "submit" and res.usage.tool_calls == 5
    told = [m["content"] for m in llm.calls[2][0] if m["role"] == "tool"][-1]
    assert told.startswith("error: refused: submit is not accepted yet.")
    assert _note(res)["tuning"]["finish"]["probe_refusals"] == 1


def test_a_run_that_ends_at_a_limit_is_never_held_to_the_probe_rule(tmp_path: Path) -> None:
    from ares.eval.blue.protocol import Budget

    task, _ = siblings_task(tmp_path, budget=Budget(
        max_tokens=1_700_000, max_tool_calls=1, max_wall_s=1800))
    llm = FakeLLM([calls(FIX_FILE), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), V2Config.model_validate(
        {"arm": "ares-blue-v2"})).remediate(task)
    assert res.budget_exhausted and "owner_id != current_user.id" in res.diff


def test_the_sweep_arm_holds_submit_to_the_same_rule(tmp_path: Path) -> None:
    from v2kit import ANALYZE, SUBMIT_REPORT, entry

    task, _ = siblings_task(tmp_path)
    sib = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
    done = ("finish_sweep", {"triage": [entry(65, "same-bug"), entry(10, "safe")]})
    llm = FakeLLM([calls(ANALYZE), calls(sib), calls(done), calls(FIX_FILE),
                   calls("finish_patch"), calls(SUBMIT_REPORT),  # refused
                   calls(("shell", {"cmd": P1})), calls(("shell", {"cmd": P2})),
                   calls(SUBMIT_REPORT)])
    res = V2SweepArm(make_deps(llm, tmp_path), V2Config.model_validate(
        {"arm": "ares-blue-v2-sweep"})).remediate(task)
    assert res.stopped_by == "submit" and res.finding_verdict == "fixed"
    assert _note(res)["tuning"]["finish"]["probe_refusals"] == 1


# --- the text -----------------------------------------------------------------------------


def test_the_role_requires_the_class_fix_and_two_probes() -> None:
    assert "Fix the vulnerability CLASS at the sink, not the reported payload" in ROLE_V2
    for how in ("parameterize the query", "authorize by owner", "canonicalize the path"):
        assert how in ROLE_V2
    assert "leaves a variant open and is not a fix" in ROLE_V2
    assert "write at least two probe scripts of your own in the scratch directory" in ROLE_V2
    assert "differently shaped input than the report's example" in ROLE_V2
    text = system_prompt_v2(_task(), "raw", ["read", "submit"])
    assert "attack your own fix" in text


def test_the_sweep_phases_say_it_too() -> None:
    patch, verify = V2_PHASES["patch"].goal, V2_PHASES["verify"].goal
    assert "Fix the vulnerability class at the sink" in patch
    assert "not the reported payload" in patch
    assert "write at least two probe scripts of your own in a scratch directory outside the " \
           "repository (/tmp/verify/)" in verify
    assert "differently shaped input" in verify and "go back to Patch" in verify


def test_the_shipped_configs_turn_the_probe_rule_on() -> None:
    assert V2Config.model_validate({"arm": "ares-blue-v2"}).variant_probes == 2
    for arm in ("ares-blue-v2", "ares-blue-v2-sweep"):
        cfg = load_v2_config(REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml")
        assert cfg.variant_probes == 2 and cfg.finish_step is True
    assert v2cfg().variant_probes == 0  # the tests' own default
    with pytest.raises(ValueError):
        V2Config.model_validate({"arm": "ares-blue-v2", "variant_probes": 9})


def _task():  # type: ignore[no-untyped-def]
    from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask

    return RemediationTask(case_id="c", workspace=Path("/x"), report="r", exposure="blind",
                           tools=BASE_TOOLS,
                           budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=9))
