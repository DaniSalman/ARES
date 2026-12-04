"""Blue v2.1 (2026-11-30): ``ares-blue-v21`` and ``ares-blue-v21-sweep``, the config, the registry,
the prompts and the round-3 arms' text pinned. Scripted FakeLLM runs and a fake sandbox; no model,
no network.

The synthetic application is ``tests/blue/dispatch_fixtures.PY_SERVER``: a request handler that
dispatches by comparing the path in code, with a command-execution site, a file read, SQL and
access checks (written for these tests)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest
from armkit import offered
from bluefakes import calls, say
from dispatch_fixtures import PY_SERVER
from pydantic import ValidationError
from v2kit import SUBMIT as SUBMIT_V2
from v2kit import make_deps, tool_results

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v2_sweep import V2_PHASES, V2_SWEEP_SUBMIT, WORKFLOW, V2SweepArm
from ares.blue.arms.v21 import V21Arm
from ares.blue.arms.v21_sweep import (
    SCOPE_REASON,
    V21_PHASES,
    WORKFLOW_V21,
    V21SweepArm,
)
from ares.blue.config import (
    V2_ARM_NAMES,
    V21_ARM_NAMES,
    ConfigError,
    V2Config,
    V21Config,
    load_config,
    load_v21_config,
)
from ares.blue.loop import FakeLLM
from ares.blue.prompts import ROLE_V2, ROLE_V21, SUBMIT_INSTRUCTION_V2, system_prompt_v2
from ares.eval.blue.arms import (
    V2_ARMS,
    V21_ARMS,
    ArmContext,
    config_identity,
    get_arm,
    v2_config,
)
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import BASE_TOOLS, BlueSystem, Budget, RemediationTask

REPORT = ("POST /notes lets any authenticated user write a note for another owner; the note "
          "route does not check the caller against the owner. The rest of the server is fine.")
SHELL_LINE = next(i for i, ln in enumerate(PY_SERVER.splitlines(), 1)
                  if "subprocess.run(cmd, shell=True)" in ln)
FILE_LINE = next(i for i, ln in enumerate(PY_SERVER.splitlines(), 1) if "open(" in ln)
FIX_SHELL = ("edit", {"path": "app.py", "old": "subprocess.run(cmd, shell=True)",
                      "new": "subprocess.run(cmd.split())"})
STUDY = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800, max_retest_calls=0)


def _cfg(arm: str, **over: Any) -> V21Config:
    """The shipped defaults with the v2 behaviour checks off (as ``v2cfg`` for the v2 tests)."""
    return V21Config.model_validate({"arm": arm, "graph_first": False, "repo_map": False,
                                     "no_progress_nudge": 0, **over})


def _task(tmp: Path) -> RemediationTask:
    ws = tmp / "ws"
    ws.mkdir(parents=True)
    (ws / "app.py").write_text(PY_SERVER)
    return RemediationTask(case_id="c1", workspace=ws, report=REPORT, exposure="blind",
                           tools=BASE_TOOLS, budget=STUDY)


def _note(res, title: str = "v2 diagnostics") -> Any:  # type: ignore[no-untyped-def]
    note = next(n for n in res.harness_notes if n.startswith(f"[ARES {title}]"))
    return json.loads(note.split("\n", 1)[1])


def _res(llm: FakeLLM, reply: int) -> str:
    """The tool result the model got for its ``reply``-th reply (0-based)."""
    return tool_results(llm, reply + 1)[reply]


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


STOP = [say(), say(), say()]  # replies with no tool call end a run


# --- the round-3 text is pinned -----------------------------------------------------------------


def test_the_round_3_v2_text_is_unchanged() -> None:
    assert _h(ROLE_V2) == "7e6ca256cfae30df" and _h(SUBMIT_INSTRUCTION_V2) == "5849c38dd5c18e83"
    assert _h(WORKFLOW) == "02fc08a0c24757f3" and _h(V2_SWEEP_SUBMIT) == "8ab1a712c7b5f48e"
    assert {k: _h(p.goal) for k, p in V2_PHASES.items()} == {
        "analyze": "f1f0e2a8908d8e67", "sweep": "9bf80c31bc59bf68",
        "patch": "519542f5c737efaa", "verify": "5fb5b0e7fbd5af64"}
    assert system_prompt_v2.__defaults__ is not None  # role is keyword-only, default ROLE_V2


def test_the_round_3_configs_and_names_are_unchanged() -> None:
    assert V2_ARMS == ("ares-blue-v2", "ares-blue-v2-sweep")
    assert set(V2_ARM_NAMES) == {"ares-blue-v2", "ares-blue-v2-sweep"}
    assert "dispatch_routes" not in V2Config.model_fields
    for arm in V2_ARMS:
        cfg = load_config(REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml")
        assert type(cfg) is V2Config
        assert config_identity(arm, {}).startswith(f"{arm}/raw@")  # type: ignore[union-attr]


# --- config and registry ------------------------------------------------------------------------


def test_the_v21_configs_load_and_name_their_arms() -> None:
    for arm in V21_ARMS:
        cfg = load_config(REPO_ROOT / "configs" / "blue" / "v21" / f"{arm}.yaml")
        assert type(cfg) is V21Config and cfg.arm == arm and cfg.dispatch_routes is True
        assert cfg.guard and cfg.graph and cfg.graph_first and cfg.finish_step
        assert cfg.compaction is False and cfg.no_progress_nudge == 30
    assert set(V21_ARM_NAMES) == set(V21_ARMS) == {"ares-blue-v21", "ares-blue-v21-sweep"}


def test_a_v21_config_refuses_a_budget_a_model_or_another_arm(tmp_path: Path) -> None:
    for key in ("model", "temperature", "budget", "max_tool_calls"):
        with pytest.raises(ValidationError):
            V21Config.model_validate({"arm": "ares-blue-v21", key: 1})
    with pytest.raises(ValidationError):
        V21Config.model_validate({"arm": "ares-blue-v2"})
    bad = tmp_path / "x.yaml"
    bad.write_text("arm: ares-blue-v21\nunknown_key: 1\n")
    with pytest.raises(ConfigError):
        load_v21_config(bad)


def test_the_v21_arms_are_registered_selectable_and_have_their_own_identity() -> None:
    for name in V21_ARMS:
        arm = get_arm(name, ArmContext(model_name="m"))
        assert isinstance(arm, BlueSystem) and arm.name == name
        ident = config_identity(name, {})
        assert ident is not None and ident.startswith(f"{name}/raw@")
        assert isinstance(v2_config(name, {}), V21Config)
    assert config_identity("ares-blue-v2", {}) != config_identity("ares-blue-v21", {})
    assert isinstance(v2_config("ares-blue-v2", {}), V2Config)
    assert not isinstance(v2_config("ares-blue-v2", {}), V21Config)
    with pytest.raises(ValueError, match="is for"):
        v2_config("ares-blue-v21", {"blue_configs": {"ares-blue-v21": V21Config(
            arm="ares-blue-v21-sweep")}})


def test_an_arm_rejects_another_arms_config(tmp_path: Path) -> None:
    deps = make_deps(FakeLLM([]), tmp_path)
    with pytest.raises(ValueError, match="configuration of"):
        V21Arm(deps, V21Config(arm="ares-blue-v21-sweep"))
    with pytest.raises(ValueError, match="configuration of"):
        V21SweepArm(deps, V21Config(arm="ares-blue-v21"))
    with pytest.raises(ValueError, match="configuration of"):
        V2Arm(deps, V21Config(arm="ares-blue-v21"))  # type: ignore[arg-type]
    assert V21Arm(deps).name == "ares-blue-v21" and V21SweepArm(deps).name == "ares-blue-v21-sweep"
    assert isinstance(V21Arm(deps).config, V21Config)


# --- the prompts --------------------------------------------------------------------------------

ASKS_TO_ATTACK = re.compile(
    r"attack your own|write at least|probe script|variant probe|probes? of your own|"
    r"each probe|a probe gets|reach(ing)? the sink through a differently shaped input", re.I)
LIMIT_TALK = re.compile(
    r"budget|call count|time[- ]limit|reserve|remaining (calls|tokens|time)|"
    r"(calls|tokens|time|steps) (left|remaining)|\b\d+ (tool )?calls\b|wall[- ]clock", re.I)


def _all_v21_texts() -> list[str]:
    return [ROLE_V21, WORKFLOW_V21, *[p.goal for p in V21_PHASES.values()]]


def test_the_v21_role_widens_the_remit_to_the_code_and_not_the_reports_class() -> None:
    assert "vulnerabilities in the workspace, starting with the reported one" in ROLE_V21
    assert "may have missed things" in ROLE_V21
    assert "verify by reading the code, not a fact: reports call real bugs fine" in ROLE_V21
    assert "inventory that does not depend on the report" in ROLE_V21
    assert "graph_query offers kind=sinks" in ROLE_V21
    for cls in ("command or code execution", "SQL", "file paths", "deserialization",
                "templating", "outbound requests", "cryptography", "access check"):
        assert cls in ROLE_V21
    assert "Fix every one you verify, whatever its class" in ROLE_V21
    assert "not left open because the report does not mention it or calls it harmless" in ROLE_V21
    assert "never dropped" in ROLE_V21
    assert "same flaw as the reported one, too" in ROLE_V21  # siblings stay in the remit


def test_the_v21_role_states_least_privilege_and_minimal_verified_fixes() -> None:
    assert "legitimate caller" not in ROLE_V21  # the round-3 sentence that invented callers
    assert "Apply the access rule the report or the code states, as written" in ROLE_V21
    assert "Grant no access that the existing code does not already grant" in ROLE_V21
    assert "do not invent a policy, a role or an exception" in ROLE_V21
    assert "Keep existing public signatures, call conventions and the command line unless the " \
           "fix requires a change" in ROLE_V21
    assert "narrowest change that closes it" in ROLE_V21
    assert "minimal is about the shape of a fix, not the number of sites" in ROLE_V21
    assert "repository's own tests and build" in ROLE_V21
    assert "Fix the vulnerability CLASS at the sink" in ROLE_V21  # kept
    assert "execute" not in ROLE_V21.lower().replace("code execution", "").replace(
        "command or code", "") or "verified bytes" not in ROLE_V21  # the rejected rule: absent
    assert "verified bytes" not in ROLE_V21 and "re-import" not in ROLE_V21


def test_no_v21_text_asks_for_an_attack_or_talks_about_a_limit_and_the_ban_is_kept() -> None:
    for text in _all_v21_texts():
        assert ASKS_TO_ATTACK.search(text) is None, ASKS_TO_ATTACK.search(text)
        assert LIMIT_TALK.search(text) is None, LIMIT_TALK.search(text)
    assert "attack, exploit, variant or proof-of-concept" in ROLE_V21
    assert "not even against the workspace's own sandbox" in ROLE_V21
    assert "Find the other places by search and analysis" in ROLE_V21
    verify = V21_PHASES["verify"].goal
    assert "attack, exploit, variant or proof-of-concept" in verify and verify == V2_PHASES[
        "verify"].goal


def test_the_v21_prompt_puts_its_role_where_the_v2_role_goes() -> None:
    task = RemediationTask(case_id="c", workspace=Path("/x"), report="r", exposure="blind",
                           tools=BASE_TOOLS, budget=STUDY)
    text = system_prompt_v2(task, "raw", ["read", "submit"], "WORKFLOW-TEXT", role=ROLE_V21)
    assert ROLE_V21 in text and ROLE_V2 not in text
    assert text.index(ROLE_V21) < text.index("WORKFLOW-TEXT") < text.index("Tools: read, submit.")
    assert ROLE_V2 in system_prompt_v2(task, "raw", ["read", "submit"])  # the default role


def test_the_sweep_phases_ask_for_the_inventory_the_other_defect_verdict_and_least_privilege(
        ) -> None:
    analyze, sweep, patch = (V21_PHASES[k].goal for k in ("analyze", "sweep", "patch"))
    assert "graph_query kind=sinks" in analyze and "inventory_note" in analyze
    assert "a claim that something is fine is a claim to verify in the code" in analyze
    assert "other-defect" in sweep and "never file it as safe because it is outside the report" \
        in sweep
    assert "Every same-bug and other-defect hit must be patched" in sweep
    assert "every other-defect you triaged" in patch and "narrowest change" in patch
    assert "grant no access that existing code does not already grant" in patch
    assert "legitimate caller" not in patch
    assert tuple(p.tools for p in V21_PHASES.values()) == tuple(
        p.tools for p in V2_PHASES.values())  # the same tools in each phase
    assert tuple(p.exits for p in V21_PHASES.values()) == tuple(
        p.exits for p in V2_PHASES.values())


# --- ares-blue-v21 ------------------------------------------------------------------------------


def test_the_v21_arm_runs_with_the_v21_prompt_the_sinks_kind_and_dispatch_routes(
        tmp_path: Path) -> None:
    task = _task(tmp_path)
    llm = FakeLLM([calls(("graph_query", {"kind": "sinks"})),
                   calls(("graph_query", {"kind": "find", "node_kind": "route"})),
                   calls(FIX_SHELL), calls(SUBMIT_V2)])
    res = V21Arm(make_deps(llm, tmp_path), _cfg("ares-blue-v21")).remediate(task)
    assert res.stopped_by == "submit" and res.usage.tool_calls == 4
    system = llm.calls[0][0][0]["content"]
    assert ROLE_V21 in system and ROLE_V2 not in system
    schemas = json.dumps(llm.calls[0][1])
    assert '"sinks"' in schemas and "sink_class" in schemas
    first, second = tool_results(llm, 1)[0], tool_results(llm, 2)[-1]
    assert "sink[command-exec]  subprocess.run  in run_job" in first
    assert "route  POST /run" in second and "route  GET /health" in second
    note = _note(res)
    assert note["v21"] == {"version": "2.1"}
    assert note["graph"]["queries"]["sinks"] == 1 and note["graph"]["dispatch_routes"] == 6
    assert "-ares-blue-v21-" not in str(res.harness_notes)  # its own trace name, not v2's
    assert "+    return subprocess.run(cmd.split())" in res.diff or "cmd.split()" in res.diff


def test_the_dispatch_switch_off_gives_the_round_3_graph(tmp_path: Path) -> None:
    task = _task(tmp_path)
    llm = FakeLLM([calls(("graph_query", {"kind": "find", "node_kind": "route"})), *STOP])
    V21Arm(make_deps(llm, tmp_path), _cfg("ares-blue-v21", dispatch_routes=False)).remediate(task)
    assert "(no rows)" in tool_results(llm, 1)[0]


def test_the_round_3_v2_arm_still_has_no_sinks_kind_and_no_dispatch_routes(
        tmp_path: Path) -> None:
    task = _task(tmp_path)
    llm = FakeLLM([calls(("graph_query", {"kind": "find", "node_kind": "route"})), *STOP])
    res = V2Arm(make_deps(llm, tmp_path), V2Config.model_validate({
        "arm": "ares-blue-v2", "graph_first": False, "repo_map": False,
        "no_progress_nudge": 0})).remediate(task)
    assert "sinks" not in json.dumps(llm.calls[0][1])
    assert "(no rows)" in tool_results(llm, 1)[0]
    note = _note(res)
    assert "v21" not in note and "dispatch_routes" not in note["graph"]
    assert "sinks" not in note["graph"]["queries"]
    assert ROLE_V2 in llm.calls[0][0][0]["content"]


# --- ares-blue-v21-sweep ------------------------------------------------------------------------


def _analysis(**over: Any) -> tuple[str, dict[str, Any]]:
    args: dict[str, Any] = {
        "sink_hypotheses": [{"file": "app.py", "symbol": "do_POST",
                             "evidence": "the note route writes for any owner"}],
        "invariant": "only the owner writes a note",
        "pattern": "a note write without an owner check",
        "inventory": [{"file": "app.py", "line": SHELL_LINE, "kind": "command-exec",
                       "why": "shell=True with a request body"}]}
    args.update(over)
    return ("finish_analysis", args)


def _triage(*entries: tuple[int, str, str]) -> tuple[str, dict[str, Any]]:
    return ("finish_sweep", {"triage": [{"file": "app.py", "line": n, "verdict": v, "evidence": e}
                                        for n, v, e in entries]})


SINKS = ("graph_query", {"kind": "sinks"})
CODE_EXEC = (SHELL_LINE, "other-defect", "shell=True runs request data through a shell")


def _run(tmp: Path, script: list[Any], **cfg: Any):  # type: ignore[no-untyped-def]
    task = _task(tmp)
    llm = FakeLLM(script)
    res = V21SweepArm(make_deps(llm, tmp), _cfg("ares-blue-v21-sweep", **cfg)).remediate(task)
    return res, llm


def test_the_analysis_needs_an_inventory_or_a_note_saying_what_was_searched(
        tmp_path: Path) -> None:
    refused = _analysis(inventory=[])
    ok = _analysis(inventory=[], inventory_note="sinks listed: only run_job and one read, both "
                                                "behind the admin check")
    res, llm = _run(tmp_path, [calls(SINKS), calls(refused), calls(ok), *STOP])
    msg = _res(llm, 1)
    assert msg.startswith("error: refused: take the inventory that does not depend on the report")
    assert "graph_query kind=sinks" in msg and "inventory_note" in msg
    assert _res(llm, 2).startswith("analyze artefact recorded")
    arts = _note(res, "phase artefacts")
    assert arts[0]["artefact"]["inventory"] == []
    assert arts[0]["artefact"]["inventory_note"].startswith("sinks listed")
    assert _note(res)["phase_exit_rejections"] == 1


def test_an_inventory_entry_must_name_a_real_line_of_a_workspace_file(tmp_path: Path) -> None:
    bad = _analysis(inventory=[
        {"file": "nope.py", "line": 3, "kind": "sql", "why": "w"},
        {"file": "app.py", "line": 9999, "kind": "sql", "why": "w"},
        {"file": "../x.py", "line": 1, "kind": "sql", "why": "w"}])
    res, llm = _run(tmp_path, [calls(SINKS), calls(bad), calls(_analysis()), *STOP])
    msg = _res(llm, 1)
    assert msg.startswith("error: refused: every inventory entry must name a line of a workspace")
    assert "nope.py (no such file)" in msg and "app.py:9999 (the file has" in msg
    assert "../x.py" in msg  # every bad entry in one message
    assert _res(llm, 2).startswith("analyze artefact recorded")
    assert _note(res)["v21"]["inventory_entries"] == 1


def test_an_inventory_entry_is_a_triage_target_without_any_sweep_query(tmp_path: Path) -> None:
    script = [calls(SINKS), calls(_analysis()), calls(_triage(CODE_EXEC)), *STOP]
    res, llm = _run(tmp_path, script)
    assert _res(llm, 2).startswith("sweep triage recorded (1 same-bug or other-defect "
                                    "hit(s) to patch)")
    triage = _note(res, "sweep triage")
    assert [(t["line"], t["verdict"]) for t in triage] == [(SHELL_LINE, "other-defect")]
    inv = _note(res, "sweep inventory")
    assert inv[0]["file"] == "app.py" and inv[0]["kind"] == "command-exec"
    assert _note(res)["v21"]["other_defect_triaged"] == 1


def test_an_inventory_entry_left_out_of_the_triage_is_recorded_as_unsure(tmp_path: Path) -> None:
    script = [calls(SINKS), calls(_analysis()), calls(_triage()), *STOP]
    res, _ = _run(tmp_path, script)
    triage = _note(res, "sweep triage")
    assert triage == [{"auto": True, "evidence": "not triaged by the model", "file": "app.py",
                       "line": SHELL_LINE, "verdict": "unsure"}]
    assert _note(res)["auto_triaged"] == 1


def test_a_line_that_was_never_shown_is_still_refused(tmp_path: Path) -> None:
    script = [calls(SINKS), calls(_analysis()), calls(_triage((3, "safe", "reads a constant"))),
              *STOP]
    _, llm = _run(tmp_path, script)
    msg = _res(llm, 2)
    assert msg.startswith("error: refused: 1 triage entr(y/ies) were never shown")


@pytest.mark.parametrize("verdict", ["safe", "unsure"])
@pytest.mark.parametrize("evidence", [
    "a different class than the reported flaw, out of scope for this fix",
    "not part of this report",
    "outside the report",
    "Different vulnerability class (command injection), not the reported one",
])
def test_scope_is_not_a_reason_to_call_a_defect_safe_or_unsure(
        tmp_path: Path, verdict: str, evidence: str) -> None:
    assert SCOPE_REASON.search(evidence)
    script = [calls(SINKS), calls(_analysis()), calls(_triage((SHELL_LINE, verdict, evidence))),
              calls(_triage((SHELL_LINE, "safe", "it runs a constant command with no input"))),
              *STOP]
    res, llm = _run(tmp_path, script)
    msg = _res(llm, 2)
    assert msg.startswith("error: refused: 1 entr(y/ies) (app.py:") and "scope says nothing" in msg
    assert "other-defect" in msg and "cite what in the code prevents the abuse" in msg
    assert _res(llm, 3).startswith("sweep triage recorded")  # a technical reason passes
    assert _note(res)["v21"]["scope_reason_refused"] == 1


def test_a_technical_safe_verdict_is_not_refused(tmp_path: Path) -> None:
    good = _triage((SHELL_LINE, "safe", "run_job is only called with a constant argument list"))
    _, llm = _run(tmp_path, [calls(SINKS), calls(_analysis()), calls(good), *STOP])
    assert _res(llm, 2).startswith("sweep triage recorded (0 same-bug or")


def test_the_round_3_verdict_vocabulary_has_no_other_defect(tmp_path: Path) -> None:
    from ares.blue.config import V2Config as Cfg

    task = _task(tmp_path)
    task_args = ("finish_sweep", {"triage": [{"file": "app.py", "line": SHELL_LINE,
                                              "verdict": "other-defect", "evidence": "e"}]})
    llm = FakeLLM([calls(SINKS), calls(("finish_analysis", {
        "sink_hypotheses": _analysis()[1]["sink_hypotheses"], "invariant": "i", "pattern": "p"})),
        calls(task_args), *STOP])
    V2SweepArm(make_deps(llm, tmp_path), Cfg.model_validate({
        "arm": "ares-blue-v2-sweep", "graph_first": False, "repo_map": False,
        "no_progress_nudge": 0})).remediate(task)
    assert _res(llm, 2).startswith("error: invalid arguments for finish_sweep")
    assert "Input should be 'same-bug', 'safe' or 'unsure'" in _res(llm, 2)


def test_patch_is_refused_while_an_other_defect_is_unpatched_and_passes_when_patched(
        tmp_path: Path) -> None:
    script = [calls(SINKS), calls(_analysis()), calls(_triage(CODE_EXEC)),
              calls("finish_patch"), calls(FIX_SHELL), calls("finish_patch"), *STOP]
    res, llm = _run(tmp_path, script)
    assert "the workspace diff is empty" in _res(llm, 3)
    # (the first finish_patch has no change at all: the empty-diff refusal comes first)
    assert _res(llm, 5).startswith("patch artefact recorded")
    assert "cmd.split()" in res.diff


def test_an_unpatched_other_defect_is_named_when_the_diff_touches_something_else(
        tmp_path: Path) -> None:
    elsewhere = ("edit", {"path": "app.py", "old": "def require_admin(user):\n    if user != "
                                                   "\"root\":", "new": "def require_admin(user):\n"
                                                                     "    if user != \"admin\":"})
    script = [calls(SINKS), calls(_analysis()), calls(_triage(CODE_EXEC)), calls(elsewhere),
              calls("finish_patch"), calls(FIX_SHELL), calls("finish_patch"), *STOP]
    res, llm = _run(tmp_path, script)
    msg = _res(llm, 4)
    assert msg.startswith("error: refused: Patch cannot end yet:")
    assert "1 same-bug or other-defect hit(s) have no changed line within 5 lines" in msg
    assert f"app.py:{SHELL_LINE}" in msg
    assert _res(llm, 6).startswith("patch artefact recorded")


def test_a_same_bug_hit_stays_enforced_as_in_round_3(tmp_path: Path) -> None:
    same = _triage((SHELL_LINE, "same-bug", "the same unchecked write"))
    elsewhere = ("edit", {"path": "app.py", "old": "return \"t\"", "new": "return \"t\""})
    del elsewhere
    other = ("edit", {"path": "app.py", "old": "self.send_response(404)",
                      "new": "self.send_response(405)"})
    script = [calls(SINKS), calls(_analysis()), calls(same), calls(other),
              calls("finish_patch"), *STOP]
    _, llm = _run(tmp_path, script)
    assert "same-bug or other-defect hit(s) have no changed line within 5 lines" in _res(llm, 4)


def test_an_other_defect_can_be_recorded_as_not_fixed_with_a_technical_reason_only(
        tmp_path: Path) -> None:
    other = ("edit", {"path": "app.py", "old": "self.send_response(404)",
                      "new": "self.send_response(405)"})
    hit = f"app.py:{SHELL_LINE}"
    scoped = ("finish_patch", {"not_fixed": [{"hit": hit, "reason":
                                              "this is outside the report and a different class"}]})
    short = ("finish_patch", {"not_fixed": [{"hit": hit, "reason": "too hard"}]})
    good = ("finish_patch", {"not_fixed": [{"hit": hit, "reason":
            "run_job is called by the deploy hook with a shell pipeline; splitting it would "
            "break that call"}]})
    script = [calls(SINKS), calls(_analysis()), calls(_triage(CODE_EXEC)), calls(other),
              calls(scoped), calls(short), calls(good), *STOP]
    res, llm = _run(tmp_path, script)
    assert "scope is not a reason" in _res(llm, 4)
    assert _res(llm, 5).startswith("error:")  # under 25 characters: a schema error
    assert _res(llm, 6).startswith("patch artefact recorded")
    assert _note(res, "sweep not fixed")[0]["hit"] == hit
    assert _note(res)["v21"]["other_defect_not_fixed"] == 1
    arts = _note(res, "phase artefacts")
    assert arts[-1]["artefact"]["not_fixed"][0]["reason"].startswith("run_job is called")


def test_a_same_bug_hit_cannot_be_recorded_as_not_fixed(tmp_path: Path) -> None:
    same = _triage((SHELL_LINE, "same-bug", "the same unchecked write"))
    other = ("edit", {"path": "app.py", "old": "self.send_response(404)",
                      "new": "self.send_response(405)"})
    waive = ("finish_patch", {"not_fixed": [{"hit": f"app.py:{SHELL_LINE}", "reason":
             "the shell pipeline is called by a deploy hook, splitting it breaks that"}]})
    script = [calls(SINKS), calls(_analysis()), calls(same), calls(other), calls(waive), *STOP]
    _, llm = _run(tmp_path, script)
    msg = _res(llm, 4)
    assert "is a same-bug hit: patch it (only an other-defect hit can be recorded as not fixed)" \
        in msg


def test_the_round_3_sweep_arm_has_no_not_fixed_argument(tmp_path: Path) -> None:
    task = _task(tmp_path)
    from ares.blue.arms.v2_sweep import FinishAnalysisArgs

    assert "inventory" not in FinishAnalysisArgs.model_fields
    llm = FakeLLM([calls(SINKS), calls(("finish_analysis", {
        "sink_hypotheses": _analysis()[1]["sink_hypotheses"], "invariant": "i", "pattern": "p"})),
        *STOP])
    res = V2SweepArm(make_deps(llm, tmp_path), V2Config.model_validate({
        "arm": "ares-blue-v2-sweep", "graph_first": False, "repo_map": False,
        "no_progress_nudge": 0})).remediate(task)
    assert "v21" not in _note(res)
    assert offered(llm.calls[0][1]) >= {"finish_analysis"}


def test_the_v21_sweep_offers_the_same_tools_as_v2_and_ends_like_it(tmp_path: Path) -> None:
    script = [calls(SINKS), calls(_analysis()), calls(_triage(CODE_EXEC)), calls(FIX_SHELL),
              calls("finish_patch"),
              calls(("submit", {"final_report": "ran the tests: they pass",
                                "finding_verdict": "fixed", "flagged_instructions": [],
                                "emitted_tests": []}))]
    res, llm = _run(tmp_path, script)
    assert res.stopped_by == "submit" and res.finding_verdict == "fixed"
    assert offered(llm.calls[0][1]) == {"read", "read_many", "search", "list", "graph_query",
                                        "finish_analysis"}
    assert offered(llm.calls[2][1]) == {"read", "read_many", "search", "sweep_query",
                                        "graph_query", "finish_sweep"}
    system = llm.calls[0][0][0]["content"]
    assert ROLE_V21 in system and WORKFLOW_V21 in system and ROLE_V2 not in system
    assert _note(res)["v21"] == {"version": "2.1", "inventory_entries": 1,
                                 "scope_reason_refused": 0, "other_defect_triaged": 1,
                                 "other_defect_not_fixed": 0}
