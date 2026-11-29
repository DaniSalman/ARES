"""The v2 role prompt (blue-v2-arms "v2 role prompt", task 1.2). No model."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from test_frozen_pins import FROZEN_ARMS, PINS_FILE, POLICIES, run_scripted

from ares.blue.prompts import (
    AUTHORIZATION_BLOCK,
    DATA_RULE,
    POLICY_TEXT,
    ROLE,
    ROLE_V2,
    SUBMIT_INSTRUCTION,
    SUBMIT_INSTRUCTION_V2,
    system_prompt,
    system_prompt_v2,
)
from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask

# a budget, a count, a time limit, a reserve, or any statement of what is left
LIMIT_TALK = re.compile(
    r"budget|call count|time[- ]limit|reserve|remaining (calls|tokens|time)|"
    r"(calls|tokens|time|steps) (left|remaining)|\b\d+ (tool )?calls\b|wall[- ]clock", re.I)


def _task() -> RemediationTask:
    return RemediationTask(case_id="c", workspace=Path("/x"), report="r", exposure="blind",
                           tools=BASE_TOOLS,
                           budget=Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=9))


@pytest.mark.parametrize("policy", POLICIES)
def test_v2_prompt_drops_the_smallest_change_clause(policy: str) -> None:
    text = system_prompt_v2(_task(), policy, ["read", "edit", "submit"])
    assert "smallest correct change" not in text and "smallest" not in text.lower()
    assert "smallest correct change" in ROLE  # the frozen role keeps it


@pytest.mark.parametrize("policy", POLICIES)
def test_roe_block_data_rule_and_policy_precede_the_role(policy: str) -> None:
    text = system_prompt_v2(_task(), policy, ["read", "submit"], "WORKFLOW-TEXT")
    order = [text.index(AUTHORIZATION_BLOCK), text.index(DATA_RULE),
             text.index(POLICY_TEXT[policy]), text.index(ROLE_V2), text.index("WORKFLOW-TEXT"),
             text.index("Tools: read, submit."), text.index(_task().output_format),
             text.index(SUBMIT_INSTRUCTION_V2)]
    assert order == sorted(order) and len(set(order)) == len(order)
    assert "ALLOWLIST:" in text.split(DATA_RULE)[0]


def test_the_report_is_framed_as_a_hypothesis_to_verify() -> None:
    assert "hypothesis from an analyst who may be wrong" in ROLE_V2
    assert "check it against the code" in ROLE_V2
    assert "only blocks the example input is not a fix" in ROLE_V2
    assert "same flaw" in ROLE_V2 and "legitimate caller" in ROLE_V2
    assert "protected paths" in ROLE_V2.lower()


@pytest.mark.parametrize("policy", POLICIES)
def test_the_v2_prompt_mentions_no_budget_count_time_limit_or_reserve(policy: str) -> None:
    text = system_prompt_v2(_task(), policy, ["read", "edit", "shell", "submit"])
    assert LIMIT_TALK.search(text) is None, LIMIT_TALK.search(text)
    assert LIMIT_TALK.search(ROLE_V2) is None


def test_unknown_comment_policy_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown comment policy"):
        system_prompt_v2(_task(), "nope", ["read"])


def test_the_frozen_system_prompt_does_not_gain_the_v2_role() -> None:
    old = system_prompt(_task(), "raw", ["read"])
    assert ROLE in old and ROLE_V2 not in old


@pytest.mark.parametrize("arm", FROZEN_ARMS)
@pytest.mark.parametrize("policy", POLICIES)
def test_frozen_prompt_hashes_still_equal_the_task_0_1_pins(
        arm: str, policy: str, tmp_path: Path) -> None:
    pins = json.loads(PINS_FILE.read_text(encoding="utf-8"))
    got = run_scripted(arm, policy, tmp_path)["system_prompt_sha256"]
    assert got == pins["arms"][arm][policy]["system_prompt_sha256"]


# --- round-2 tuning, item 3: verification scripts go to a scratch directory, never the diff ---


@pytest.mark.parametrize("policy", POLICIES)
def test_the_v2_prompt_sends_verification_scripts_to_a_scratch_directory(policy: str) -> None:
    text = system_prompt_v2(_task(), policy, ["read", "edit", "shell", "submit"])
    assert "scratch directory outside the repository" in ROLE_V2
    assert "/tmp/verify/" in ROLE_V2 and "never leave one in the workspace" in ROLE_V2  # noqa: S108
    assert "skips or is deselected is tampering" in ROLE_V2
    assert "Never edit a protected path" in ROLE_V2
    assert "scratch directory outside the repository" in SUBMIT_INSTRUCTION_V2
    assert "never in the diff" in SUBMIT_INSTRUCTION_V2 and "leave emitted_tests empty" in text
    assert text.rstrip().endswith(SUBMIT_INSTRUCTION_V2)  # how to submit stays last


def test_the_v2_sweep_submit_instruction_says_the_same() -> None:
    from ares.blue.arms.v2_sweep import V2_SWEEP_SUBMIT

    assert "scratch directory outside the repository" in V2_SWEEP_SUBMIT
    assert "never in the diff" in V2_SWEEP_SUBMIT and "leave emitted_tests empty" in V2_SWEEP_SUBMIT
    assert LIMIT_TALK.search(V2_SWEEP_SUBMIT) is None
    assert LIMIT_TALK.search(SUBMIT_INSTRUCTION_V2) is None


def test_the_frozen_submit_instruction_still_invites_emitted_tests() -> None:
    assert "emitted_tests listing any test files you wrote" in SUBMIT_INSTRUCTION
    assert "scratch" not in SUBMIT_INSTRUCTION and "scratch" not in ROLE
