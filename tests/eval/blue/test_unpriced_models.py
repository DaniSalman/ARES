"""QA7-1: fail closed on unpriced models.

A model with no price (configs/prices.yaml, litellm) is refused unless it is
free/local (``ollama/``, the fakes, or no model) or ``--allow-unpriced`` is given;
then a spend cap is still required and the run is estimated at the dearest pin.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.cli import _model_name, _require_spend_cap, build_parser
from ares.eval.blue.prices import dearest_pin, is_free_model, resolve_price
from ares.eval.blue.protocol import Budget, Usage

BUDGET = Budget(max_tokens=1_000_000, max_tool_calls=60, max_wall_s=900)
UNPRICED = ["openai/deepseek-chat", "deepseek/deepseek-chat-v9", "acme/brand-new-model"]


@pytest.mark.parametrize("model", UNPRICED)
def test_unpriced_models_are_refused_even_with_a_cap(model: str) -> None:
    for cap in (None, 1.0):
        with pytest.raises(ValueError, match="has no price"):
            _require_spend_cap(model, BUDGET, cap)


@pytest.mark.parametrize("model", UNPRICED)
def test_allow_unpriced_still_needs_a_cap(model: str) -> None:
    with pytest.raises(ValueError, match="no spend cap"):
        _require_spend_cap(model, BUDGET, None, allow_unpriced=True)
    _require_spend_cap(model, BUDGET, 1.0, allow_unpriced=True)


def test_allowed_unpriced_model_is_estimated_at_the_dearest_pin() -> None:
    pin = dearest_pin()
    price = resolve_price("openai/deepseek-chat", allow_unpriced=True)
    assert price.priced and price.source == f"estimated:{pin.label}"
    assert price.cost(Usage(tokens_out=1_000_000)) == pytest.approx(pin.table.output_per_mtok)
    assert price.worst_run(1_000_000) >= resolve_price("deepseek/deepseek-chat").worst_run(
        1_000_000)
    assert not resolve_price("openai/deepseek-chat").priced  # only with the flag


@pytest.mark.parametrize("model", ["", "   ", "ollama/llama3", "OLLAMA_CHAT/qwen",
                                   "fake/scripted", " fake/priced "])
def test_free_and_local_models_need_nothing(model: str) -> None:
    assert is_free_model(model)
    _require_spend_cap(model, BUDGET, None)
    assert not resolve_price(model, allow_unpriced=True).priced  # never estimated


@pytest.mark.parametrize("model", ["  deepseek/deepseek-chat  ", "DeepSeek/DeepSeek-Chat",
                                   "\tdeepseek-chat\n"])
def test_padded_or_cased_names_resolve_to_the_pin(model: str) -> None:
    assert resolve_price(model).source == resolve_price("deepseek/deepseek-chat").source
    with pytest.raises(ValueError, match="no spend cap"):
        _require_spend_cap(model, BUDGET, None)


def test_model_name_from_env_and_flag_is_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARES_MODEL_NAME", "  deepseek/deepseek-chat ")
    assert _model_name("") == "deepseek/deepseek-chat"
    assert _model_name(" x ") == "x"


def test_cli_flag_parses(tmp_path: Path) -> None:
    args = build_parser().parse_args(["eval", "blue", "--allow-unpriced"])
    assert args.allow_unpriced is True
    assert build_parser().parse_args(["eval", "blue"]).allow_unpriced is False
