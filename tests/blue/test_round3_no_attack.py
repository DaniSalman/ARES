"""Round-3 tuning, T3.1 (2026-11-30): Blue never attacks.

Round 2 (T2.4) refused ``submit`` once until the agent had run two probe scripts of its own and
told it to "attack your own fix". The standing user rule is that the Blue agent must not write or
run attack, variant or proof-of-concept probes, even against its own sandbox: it finds similar
vulnerable code by search and analysis (the code graph, the sweep, grep, reading) and verifies with
the repository's own tests and build. The class-at-the-sink instruction stays. No model."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from bluefakes import calls
from v2kit import FIX_FILE, make_deps, siblings_task
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v2_sweep import V2_PHASES, V2_SWEEP_SUBMIT, WORKFLOW, V2SweepArm
from ares.blue.config import V2Config, load_v2_config
from ares.blue.loop import FakeLLM
from ares.blue.prompts import ROLE_V2, SUBMIT_INSTRUCTION_V2, system_prompt_v2
from ares.blue.tools import guard as guard_module
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.cases import REPO_ROOT

# text that ASKS for an attack: a probe, an attack on the fix, a variant or exploit script
ASKS_TO_ATTACK = re.compile(
    r"attack your own|write at least|probe script|variant probe|probes? of your own|"
    r"each probe|a probe gets|reach(ing)? the sink through a differently shaped input", re.I)
FORBIDS_ATTACK = "attack, exploit, variant or proof-of-concept"


def _note(res) -> dict:  # type: ignore[no-untyped-def,type-arg]
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])  # type: ignore[no-any-return]


def _task():  # type: ignore[no-untyped-def]
    from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask

    return RemediationTask(case_id="c", workspace=Path("/x"), report="r", exposure="blind",
                           tools=BASE_TOOLS,
                           budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=9))


# --- the text -----------------------------------------------------------------------------


def test_no_v2_prompt_asks_the_agent_to_attack_probe_or_write_variants() -> None:
    texts = [ROLE_V2, SUBMIT_INSTRUCTION_V2, V2_SWEEP_SUBMIT, WORKFLOW,
             system_prompt_v2(_task(), "raw", ["read", "shell", "submit"])]
    texts += [p.goal for p in V2_PHASES.values()]
    for text in texts:
        assert ASKS_TO_ATTACK.search(text) is None, ASKS_TO_ATTACK.search(text)


def test_the_role_and_the_verify_phase_forbid_attacking_even_the_sandbox() -> None:
    assert FORBIDS_ATTACK in ROLE_V2 and "not even against the workspace's own sandbox" in ROLE_V2
    verify = V2_PHASES["verify"].goal
    assert FORBIDS_ATTACK in verify and "not even against the workspace's own sandbox" in verify
    assert "repository's own tests and build" in ROLE_V2
    assert "repository's own tests and build" in verify


def test_similar_sites_are_found_by_search_and_analysis() -> None:
    assert "Find the other places by search and analysis only" in ROLE_V2
    assert "graph_query (siblings, unguarded routes)" in ROLE_V2
    sweep = V2_PHASES["sweep"].goal
    assert "sweep_query" in sweep and "graph_query" in sweep and "siblings" in sweep


def test_the_class_at_the_sink_instruction_is_kept() -> None:
    assert "Fix the vulnerability CLASS at the sink, not the reported payload" in ROLE_V2
    for how in ("parameterize the query", "authorize by owner", "canonicalize the path"):
        assert how in ROLE_V2
    assert "leaves a variant open and is not a fix" in ROLE_V2
    patch = V2_PHASES["patch"].goal
    assert "Fix the vulnerability class at the sink" in patch
    assert "not the reported payload" in patch


def test_the_scratch_rule_for_the_tamper_step_is_kept_without_asking_for_scripts() -> None:
    assert "scratch directory outside the repository" in ROLE_V2
    assert "scratch directory outside" in SUBMIT_INSTRUCTION_V2
    assert "never in the diff" in SUBMIT_INSTRUCTION_V2
    assert "leave emitted_tests empty" in SUBMIT_INSTRUCTION_V2
    assert "scratch directory outside the" in V2_SWEEP_SUBMIT


# --- the mechanism is gone ----------------------------------------------------------------


def test_the_probe_counter_and_the_probe_config_key_no_longer_exist() -> None:
    assert not hasattr(guard_module, "runs_code")
    assert not hasattr(guard_module.Guard, "probes_since_edit")
    assert "probe_refusals" not in V2Diagnostics().finish
    with pytest.raises(ValueError):
        V2Config.model_validate({"arm": "ares-blue-v2", "variant_probes": 2})
    for arm in ("ares-blue-v2", "ares-blue-v2-sweep"):
        text = (REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml").read_text()
        assert "variant_probes" not in text
        assert load_v2_config(REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml").finish_step


def test_the_v2_arm_submits_at_once_with_no_probe_run(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(FIX_FILE), calls(SUBMIT_V2)])
    cfg = V2Config.model_validate({"arm": "ares-blue-v2", "graph_first": False,
                                   "repo_map": False})  # otherwise the shipped defaults
    res = V2Arm(make_deps(llm, tmp_path), cfg).remediate(task)
    assert res.stopped_by == "submit" and res.usage.tool_calls == 2  # no probe was needed
    assert _note(res)["tuning"]["finish"]["refusals"] == 0


def test_the_sweep_arm_submits_at_once_after_finish_patch(tmp_path: Path) -> None:
    from v2kit import ANALYZE, SUBMIT_REPORT, entry

    task, _ = siblings_task(tmp_path)
    sib = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
    done = ("finish_sweep", {"triage": [entry(65, "same-bug"), entry(10, "safe")]})
    llm = FakeLLM([calls(ANALYZE), calls(sib), calls(done), calls(FIX_FILE),
                   calls("finish_patch"), calls(SUBMIT_REPORT)])
    res = V2SweepArm(make_deps(llm, tmp_path), V2Config.model_validate(
        {"arm": "ares-blue-v2-sweep"})).remediate(task)
    assert res.stopped_by == "submit" and res.finding_verdict == "fixed"
    assert _note(res)["tuning"]["finish"]["refusals"] == 0
