"""Blue v2.2 (2026-12-04): ``ares-blue-v22`` and ``ares-blue-v22-sweep``: the config, the registry,
the arms and the role text (root causes 1 and 2 of the v2 diagnosis). Scripted FakeLLM runs and a
fake sandbox; no model, no network.

The role drops "do not change behaviour a legitimate caller relies on" (it made the agent keep a
vulnerable documented feature) and brings back "make the smallest correct change; touch only the
files the fix needs"; "fix every place with the same flaw" becomes "the sites that make the SAME
grant or decision", with any edit outside the localized file justified in the final report. The
gate (``test_v22_gate.py``) and the nudge (``test_v22_nudge.py``) have their own tests; what the
change leaves alone is pinned in ``test_v22_unchanged.py``."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from bluefakes import calls, say
from pydantic import ValidationError
from v2kit import FIX_FILE, all_messages_text, make_deps, siblings_task
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v2_sweep import V2_PHASES, V2SweepArm
from ares.blue.arms.v21 import V21Arm
from ares.blue.arms.v22 import V22Arm
from ares.blue.arms.v22_sweep import ANALYZE_GOAL, PATCH_GOAL, SWEEP_GOAL, V22_PHASES, V22SweepArm
from ares.blue.config import (
    V2_ARM_NAMES,
    V21_ARM_NAMES,
    V22_ARM_NAMES,
    ConfigError,
    V2Config,
    V21Config,
    V22Config,
    load_config,
    load_v22_config,
)
from ares.blue.loop import FakeLLM
from ares.blue.prompts import ROLE_V2, ROLE_V21, ROLE_V22, system_prompt_v2
from ares.eval.blue.arms import (
    REAL_ARMS,
    V22_ARMS,
    ArmContext,
    config_identity,
    get_arm,
    v2_config,
)
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import BASE_TOOLS, BlueSystem, Budget, RemediationTask

STUDY = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800, max_retest_calls=0)
ASKS_TO_ATTACK = re.compile(
    r"attack your own|write at least|probe script|variant probe|probes? of your own|"
    r"each probe|a probe gets|reach(ing)? the sink through a differently shaped input", re.I)
LIMIT_TALK = re.compile(
    r"budget|call count|time[- ]limit|reserve|remaining (calls|tokens|time)|"
    r"(calls|tokens|time|steps) (left|remaining)|\b\d+ (tool )?calls\b|wall[- ]clock", re.I)
# a rule that names one vulnerability, header, address or product instead of a class
CVE_SPECIFIC = re.compile(r"CVE-|X-Forwarded|loopback|127\.0\.0\.1|localhost|\bIP\b|header", re.I)


def _cfg(arm: str, **over):  # type: ignore[no-untyped-def]
    """The shipped defaults with the gate, the repo map and the nudge off (as ``v2cfg``)."""
    return V22Config.model_validate({"arm": arm, "graph_first": False, "repo_map": False,
                                     "no_progress_nudge": 0, **over})


def _v22_texts() -> list[str]:
    return [ROLE_V22, *[p.goal for p in V22_PHASES.values()]]


def _note(res):  # type: ignore[no-untyped-def]
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])


# --- config and registry --------------------------------------------------------------------


def test_the_v22_configs_load_and_name_their_arms() -> None:
    for arm in V22_ARMS:
        cfg = load_config(REPO_ROOT / "configs" / "blue" / "v22" / f"{arm}.yaml")
        assert type(cfg) is V22Config and cfg.arm == arm
        assert cfg.guard and cfg.graph and cfg.graph_first and cfg.finish_step
        assert cfg.compaction is False and cfg.repo_map is True
        assert cfg.graph_first_lexical is True and cfg.nudge_style == "root_cause"
        assert cfg.no_progress_nudge == 40
    assert set(V22_ARM_NAMES) == set(V22_ARMS) == {"ares-blue-v22", "ares-blue-v22-sweep"}
    assert set(V22_ARMS) <= set(REAL_ARMS)
    assert not set(V22_ARM_NAMES) & (set(V2_ARM_NAMES) | set(V21_ARM_NAMES))


def test_a_v22_config_refuses_a_budget_a_model_or_another_arm(tmp_path: Path) -> None:
    for key in ("model", "temperature", "budget", "max_tool_calls", "reserve"):
        with pytest.raises(ValidationError):
            V22Config.model_validate({"arm": "ares-blue-v22", key: 1})
    for other in ("ares-blue-v2", "ares-blue-v21"):
        with pytest.raises(ValidationError):
            V22Config.model_validate({"arm": other})
        with pytest.raises(ValidationError):
            V2Config.model_validate({"arm": "ares-blue-v22"})
    with pytest.raises(ValidationError):
        V21Config.model_validate({"arm": "ares-blue-v22"})
    bad = tmp_path / "x.yaml"
    bad.write_text("arm: ares-blue-v22\nunknown_key: 1\n")
    with pytest.raises(ConfigError):
        load_v22_config(bad)


def test_the_v22_arms_are_registered_selectable_and_have_their_own_identity() -> None:
    for name in V22_ARMS:
        arm = get_arm(name, ArmContext(model_name="m"))
        assert isinstance(arm, BlueSystem) and arm.name == name
        ident = config_identity(name, {})
        assert ident is not None and ident.startswith(f"{name}/raw@")
        assert isinstance(v2_config(name, {}), V22Config)
        assert type(v2_config(name, {"blue_configs": {
            name: REPO_ROOT / "configs" / "blue" / "v22" / f"{name}.yaml"}})) is V22Config
    assert type(get_arm("ares-blue-v22", ArmContext(model_name="m"))) is V22Arm
    assert type(get_arm("ares-blue-v22-sweep", ArmContext(model_name="m"))) is V22SweepArm
    assert len({config_identity(n, {}) for n in ("ares-blue-v2", "ares-blue-v21",
                                                 "ares-blue-v22")}) == 3
    # the identity moves with a v2.2 switch (the switches are part of the arm)
    changed = V22Config.model_validate({"arm": "ares-blue-v22", "graph_first_lexical": False})
    assert config_identity("ares-blue-v22", {"blue_configs": {"ares-blue-v22": changed}}
                           ) != config_identity("ares-blue-v22", {})


def test_a_v22_arm_rejects_another_arms_config(tmp_path: Path) -> None:
    deps = make_deps(FakeLLM([]), tmp_path)
    with pytest.raises(ValueError, match="configuration of"):
        V22Arm(deps, V22Config(arm="ares-blue-v22-sweep"))
    with pytest.raises(ValueError, match="configuration of"):
        V22SweepArm(deps, V22Config(arm="ares-blue-v22"))
    with pytest.raises(ValueError, match="configuration of"):
        V2Arm(deps, V22Config(arm="ares-blue-v22"))  # type: ignore[arg-type]
    assert V22Arm(deps).name == "ares-blue-v22" and V22SweepArm(deps).name == "ares-blue-v22-sweep"
    assert isinstance(V22Arm(deps).config, V22Config)


# --- the role -------------------------------------------------------------------------------


def test_the_v22_role_has_no_legitimate_caller_sentence_and_the_smallest_change_line() -> None:
    assert "legitimate caller" not in ROLE_V22 and "relies on" not in ROLE_V22
    assert "legitimate caller" in ROLE_V2  # the v2 text it replaces is untouched
    assert "with the smallest correct change" in ROLE_V22
    assert "Make the smallest correct change: touch only the files the fix needs" in ROLE_V22
    assert "at each site change only what closes the flaw" in ROLE_V22


def test_the_v22_role_applies_the_access_rule_as_written_with_the_narrowest_reading() -> None:
    assert "Apply the access rule the report or the code states, as written" in ROLE_V22
    assert "Grant no access that the existing code does not already grant" in ROLE_V22
    assert "do not invent a policy, a role or an exception for callers you imagine" in ROLE_V22
    assert "the narrowest reading is the right one" in ROLE_V22
    assert "Keep existing public signatures, call conventions and the command line unless the " \
           "fix requires a change" in ROLE_V22


def test_the_v22_role_narrows_the_same_flaw_sweep_and_asks_for_a_justification() -> None:
    assert "Fix every place that has the same flaw" not in ROLE_V22
    assert "Look for other sites that make the SAME grant or decision as the reported flaw" \
        in ROLE_V22
    assert "A site that only looks similar, or whose flaw is a different one, is not part of " \
           "this fix" in ROLE_V22
    assert "Justify in your final report every edit outside the file where you localized the " \
           "flaw" in ROLE_V22
    assert "why the other fixes you considered would not close it" in ROLE_V22


def test_the_v22_role_starts_localisation_with_one_search_then_one_graph_query() -> None:
    assert "run ONE search over them" in ROLE_V22
    assert "run one graph_query on the route, handler or sink that the report or that search " \
           "points to before you read any file" in ROLE_V22
    assert "if graph_query is among your tools" in ROLE_V22


def test_the_v22_role_keeps_the_class_at_the_sink_the_verification_and_the_attack_ban() -> None:
    assert "Fix the vulnerability CLASS at the sink" in ROLE_V22
    assert "repository's own tests and build" in ROLE_V22
    assert "attack, exploit, variant or proof-of-concept" in ROLE_V22
    assert "not even against the workspace's own sandbox" in ROLE_V22
    assert "Find the other sites by search and analysis only" in ROLE_V22
    assert "Never edit a protected path" in ROLE_V22


def test_no_v22_text_is_vuln_specific_asks_for_an_attack_or_talks_about_a_limit() -> None:
    for text in _v22_texts():
        assert ASKS_TO_ATTACK.search(text) is None, ASKS_TO_ATTACK.search(text)
        assert LIMIT_TALK.search(text) is None, LIMIT_TALK.search(text)
        assert CVE_SPECIFIC.search(text) is None, CVE_SPECIFIC.search(text)
        assert "legitimate caller" not in text
    verify = V22_PHASES["verify"].goal
    assert "attack, exploit, variant or proof-of-concept" in verify and verify == V2_PHASES[
        "verify"].goal


def test_the_v22_prompt_puts_its_role_where_the_v2_role_goes() -> None:
    task = RemediationTask(case_id="c", workspace=Path("/x"), report="r", exposure="blind",
                           tools=BASE_TOOLS, budget=STUDY)
    text = system_prompt_v2(task, "raw", ["read", "submit"], "WORKFLOW-TEXT", role=ROLE_V22)
    assert ROLE_V22 in text and ROLE_V2 not in text and ROLE_V21 not in text
    assert text.index(ROLE_V22) < text.index("WORKFLOW-TEXT") < text.index("Tools: read, submit.")


def test_the_v22_sweep_phases_narrow_the_sweep_and_the_patch_and_keep_tools_and_exits() -> None:
    assert "other sites that make the same grant or decision as the reported flaw" in SWEEP_GOAL
    assert "only looks similar is not same-bug" in SWEEP_GOAL
    assert "Every same-bug hit must be patched" in SWEEP_GOAL
    assert "smallest correct change" in PATCH_GOAL and "touch only the files the fix needs" \
        in PATCH_GOAL
    assert "grant no access that existing code does not already grant" in PATCH_GOAL
    assert "everywhere it occurs" not in PATCH_GOAL and "legitimate caller" not in PATCH_GOAL
    assert "Justify in your final report every edit outside the file" in PATCH_GOAL
    assert ANALYZE_GOAL.startswith("Start from the report's own words: run ONE search")
    assert tuple(p.tools for p in V22_PHASES.values()) == tuple(
        p.tools for p in V2_PHASES.values())  # the same tools in each phase
    assert tuple(p.exits for p in V22_PHASES.values()) == tuple(
        p.exits for p in V2_PHASES.values())
    assert [p.name for p in V22_PHASES.values()] == [p.name for p in V2_PHASES.values()]


# --- the arms -------------------------------------------------------------------------------


def test_the_v22_arm_runs_with_the_v22_role_and_marks_its_diagnostics(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(FIX_FILE), calls(SUBMIT_V2)])
    res = V22Arm(make_deps(llm, tmp_path), _cfg("ares-blue-v22")).remediate(task)
    assert res.stopped_by == "submit" and res.usage.tool_calls == 2
    system = llm.calls[0][0][0]["content"]
    assert ROLE_V22 in system and ROLE_V2 not in system and ROLE_V21 not in system
    assert "owner_id" in res.diff  # the scripted edit is in the diff
    note = _note(res)
    assert note["v22"] == {"version": "2.2", "graph_first_lexical": True,
                           "nudge_style": "root_cause", "no_progress_nudge": 0}
    assert "v21" not in note
    assert "sinks" not in json.dumps(llm.calls[0][1])  # the v2 graph_query, not v2.1's


def test_the_v22_sweep_arm_runs_with_the_v22_role_and_phase_text(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([say(), say(), say()])
    res = V22SweepArm(make_deps(llm, tmp_path), _cfg("ares-blue-v22-sweep")).remediate(task)
    system = llm.calls[0][0][0]["content"]
    assert ROLE_V22 in system and ROLE_V2 not in system
    assert ANALYZE_GOAL in all_messages_text(llm)
    assert V2_PHASES["analyze"].goal not in all_messages_text(llm)
    assert _note(res)["v22"]["version"] == "2.2" and "phase_exit_rejections" in _note(res)


def test_the_round_3_sweep_arm_still_has_its_own_text(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([say(), say(), say()])
    cfg = V2Config.model_validate({"arm": "ares-blue-v2-sweep", "graph_first": False,
                                   "repo_map": False, "no_progress_nudge": 0})
    res = V2SweepArm(make_deps(llm, tmp_path), cfg).remediate(task)
    assert ROLE_V2 in llm.calls[0][0][0]["content"] and ANALYZE_GOAL not in all_messages_text(llm)
    assert "v22" not in _note(res)


def test_the_v21_arm_is_not_a_v22_arm(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(SUBMIT_V2)])
    res = V21Arm(make_deps(llm, tmp_path), V21Config.model_validate({
        "arm": "ares-blue-v21", "graph_first": False, "repo_map": False,
        "no_progress_nudge": 0})).remediate(task)
    assert ROLE_V21 in llm.calls[0][0][0]["content"] and ROLE_V22 not in llm.calls[0][0][0][
        "content"]
    assert "v22" not in _note(res) and _note(res)["v21"] == {"version": "2.1"}
