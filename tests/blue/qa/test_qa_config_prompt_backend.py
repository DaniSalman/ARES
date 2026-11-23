"""QA (M1): BlueConfig model resolution, the system prompt and the litellm reply mapping.

Tests marked ``xfail(strict=True, reason="QA-<n>")`` demonstrate a reported bug.
No model is called.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from bluefakes import make_ctx
from langchain_core.messages import AIMessage

from ares.blue.config import BlueConfig
from ares.blue.llm_litellm import from_langchain
from ares.blue.prompts import system_prompt

# --------------------------------------------------------------------------- #
# QA-f: a per-config model overrides the evaluator's single model
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-f: resolved_model prefers BlueConfig.model_name over "
                   "the evaluator's model, so one arm can silently run another model")
def test_the_evaluator_model_wins_or_a_mismatch_is_refused() -> None:
    cfg = BlueConfig(arm="ares-blue-single", model_name="cfg/model")
    try:
        assert cfg.resolved_model("ctx/model") == "ctx/model"
    except ValueError:
        pass  # refusing the mismatch is also acceptable


def test_control_config_model_is_used_when_the_evaluator_gives_none(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ARES_MODEL_NAME", raising=False)
    assert BlueConfig(arm="ares-blue-single", model_name="cfg/model").resolved_model() == \
        "cfg/model"


# --------------------------------------------------------------------------- #
# QA-j: the prompt's last instruction asks for a trailing JSON object, not submit
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-j: 'call submit' comes before the output-format "
                   "text, whose last word is 'end your work with a single JSON object'")
def test_the_last_instruction_of_the_prompt_is_to_call_submit(tmp_path: Path) -> None:
    task = make_ctx(tmp_path).task
    prompt = system_prompt(task, "raw", ["read", "submit"])
    assert "submit" in prompt[prompt.index(task.output_format) + len(task.output_format):]


# --------------------------------------------------------------------------- #
# QA-n: malformed tool calls from the provider are dropped silently
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-n: invalid_tool_calls (unparseable JSON args) are "
                   "dropped, so the model is nudged for 'calling no tool' and never told why")
def test_malformed_tool_calls_are_not_silently_dropped() -> None:
    ai = AIMessage(content="", invalid_tool_calls=[{
        "id": "c1", "name": "edit", "args": '{"path": "app.py", "old": ', "error": "bad json",
        "type": "invalid_tool_call"}])
    reply = from_langchain(ai, "no-such/model")
    assert reply.tool_calls or "edit" in reply.text
