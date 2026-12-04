"""The v2 study budget and ceilings files (design §2.1, §2.2; task 1.5). No model."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.prices import price_for_source
from ares.eval.blue.protocol import Budget, budget_hash

STUDY = REPO_ROOT / "configs" / "blue" / "v2-study"
REAL_JR = REPO_ROOT / "configs" / "blue" / "dev-screen" / "budget.yaml"
PIN = "pinned:deepseek-flash@2026-11-26"


def _budget(path: Path) -> Budget:
    return Budget.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def test_the_study_budget_loads_with_the_closed_schema_and_has_the_designed_values() -> None:
    b = _budget(STUDY / "budget.yaml")
    assert (b.max_wall_s, b.max_tool_calls, b.max_tokens, b.max_retest_calls) == (
        1800, 300, 1_700_000, 0)


def test_the_study_budget_is_a_different_file_with_a_different_hash_than_real_jr() -> None:
    study, jr = _budget(STUDY / "budget.yaml"), _budget(REAL_JR)
    assert budget_hash(study) != budget_hash(jr)
    assert (jr.max_wall_s, jr.max_tool_calls, jr.max_tokens) == (900, 40, 1_000_000)
    assert STUDY / "budget.yaml" != REAL_JR


def test_the_real_jr_budget_file_is_unchanged() -> None:
    import json

    pins = json.loads((REPO_ROOT / "configs/blue/v2/frozen-pins.json").read_text())
    digest = hashlib.sha256(REAL_JR.read_bytes()).hexdigest()
    assert digest == pins["files"]["configs/blue/dev-screen/budget.yaml"]


def test_the_worst_case_reservation_is_2_04_usd_at_the_pinned_dearer_rate() -> None:
    study = _budget(STUDY / "budget.yaml")
    assert price_for_source(PIN).worst_run(study.max_tokens) == pytest.approx(2.04)
    assert price_for_source(PIN).worst_run(_budget(REAL_JR).max_tokens) == pytest.approx(1.20)


def test_the_cost_ceiling_is_a_sibling_file_the_budget_schema_cannot_hold() -> None:
    ceilings = yaml.safe_load((STUDY / "ceilings.yaml").read_text(encoding="utf-8"))
    assert ceilings == {"max_cost_usd": 0.5}
    with pytest.raises(ValueError):
        Budget.model_validate({**yaml.safe_load((STUDY / "budget.yaml").read_text()),
                               "max_cost_usd": 0.5})


def test_the_header_justifies_the_numbers_from_the_301_s_maximum() -> None:
    text = (STUDY / "budget.yaml").read_text(encoding="utf-8")
    assert "301 s" in text and "binding" in text.lower() and "ceilings" in text


def test_the_user_spend_caps_are_consistent_with_the_reservation() -> None:
    """The caps (6.00 dev, 9.00 confirmatory, about 16 USD balance in total): an attempt is
    admitted only while recorded spend is at most cap - reservation."""
    reservation = price_for_source(PIN).worst_run(_budget(STUDY / "budget.yaml").max_tokens)
    assert reservation == pytest.approx(2.04)
    dev_cap, confirmatory_cap = 6.00, 9.00
    assert dev_cap + confirmatory_cap < 16.0
    assert dev_cap - reservation == pytest.approx(3.96)
    assert confirmatory_cap - reservation == pytest.approx(6.96)
