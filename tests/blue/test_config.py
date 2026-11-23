"""BlueConfig and ``configs/blue/`` (task 3.3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from ares.blue.config import ARM_NAMES, BlueConfig, ConfigError, RankerReserve, load_config
from ares.blue.loop import BudgetMeter
from ares.eval.blue.protocol import Budget

REPO = Path(__file__).resolve().parents[2]
DEV_SCREEN = REPO / "configs" / "blue" / "dev-screen"


def _write(tmp_path: Path, data: Any) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data) if not isinstance(data, str) else data, encoding="utf-8")
    return p


def test_valid_config_loads_with_defaults(tmp_path: Path) -> None:
    cfg = load_config(_write(tmp_path, {"arm": "ares-blue-single"}))
    assert cfg == BlueConfig(arm="ares-blue-single")
    assert cfg.comment_policy == "raw"
    assert (cfg.sample_n, cfg.ranker_reserve, cfg.max_loopbacks) == (3, RankerReserve(), 2)


def test_default_ranker_reserve_is_usable() -> None:
    """A ranker needs >= 1 retest when the case allows any, and tool calls for N x
    (build, suite, retest, own test on candidate and pristine) plus the pristine run."""
    reserve = RankerReserve()
    case = Budget(max_tokens=200_000, max_tool_calls=100, max_wall_s=1800.0)  # CLI defaults
    a = reserve.allowance(case, 3)
    # retests: >= 1 for the ranker, but R - n at most, so each sample keeps one (QA-d)
    assert a.max_retest_calls == 2 and a.max_tool_calls == 2 + 3 * 5 and a.max_tokens == 0
    assert a.max_wall_s == 120.0 + 3 * 120.0
    one = reserve.allowance(case.model_copy(update={"max_retest_calls": 1}), 3)
    assert one.max_retest_calls == 1  # clamped to the case, never to zero
    none = reserve.allowance(case.model_copy(update={"max_retest_calls": 0}), 3)
    assert none.max_retest_calls == 0
    tiny = reserve.allowance(Budget(max_tokens=10, max_tool_calls=4, max_wall_s=5.0), 3)
    assert (tiny.max_tool_calls, tiny.max_wall_s) == (4, 5.0)  # clamped to the case budget


def test_default_reserve_splits_the_cli_budget_with_room_for_every_sample() -> None:
    case = Budget(max_tokens=200_000, max_tool_calls=100, max_wall_s=1800.0)
    root = BudgetMeter(case)
    ranker, samples = root.split(RankerReserve().allowance(case, 3), 3)
    assert [s.budget.max_tool_calls for s in samples] == [27, 27, 27]  # (100 - 17) // 3
    assert ranker.budget.max_tool_calls == 17 + 2 and ranker.budget.max_retest_calls == 2
    assert [s.budget.max_retest_calls for s in samples] == [1, 1, 1]
    assert all(s.budget.max_tokens == 66_666 for s in samples)


def test_full_config_loads(tmp_path: Path) -> None:
    reserve = {"max_tokens": 0, "fixed_tool_calls": 1, "tool_calls_per_candidate": 6,
               "fixed_wall_s": 30.0, "wall_s_per_candidate": 60.0,
               "retest_calls_per_candidate": 2}
    data = {"arm": "ares-blue-sample", "comment_policy": "stripped-first", "sample_n": 5,
            "ranker_reserve": reserve, "max_loopbacks": 1}
    assert load_config(_write(tmp_path, data)).model_dump() == data


@pytest.mark.parametrize("bad", [
    {"arm": "ares-blue-fpq"},  # v2 arm: not a v1 dev-screen arm
    {"arm": "baseline-harness"},
    {"arm": "ares-blue-single", "comment_policy": "loose"},
    {"arm": "ares-blue-single", "temperature": 0.0},  # the evaluator's, never the config's
    {"arm": "ares-blue-sample", "temperature": 0.7},  # even the shared value is refused
    {"arm": "ares-blue-single", "model_name": "openai/gpt-4o"},
    {"arm": "ares-blue-sample", "sample_n": 0},
    {"arm": "ares-blue-sample", "ranker_reserve": 0.10},  # a fraction is no longer accepted
    {"arm": "ares-blue-sample", "ranker_reserve": {"tool_calls_per_candidate": 4}},  # < 5
    {"arm": "ares-blue-sample", "ranker_reserve": {"retest_calls_per_candidate": 0}},
    {"arm": "ares-blue-sample", "ranker_reserve": {"max_tokens": -1}},
    {"arm": "ares-blue-sample", "ranker_reserve": {"share": 0.1}},  # extra=forbid
    {"arm": "ares-blue-phased", "max_loopbacks": -1},
    {"arm": "ares-blue-phased", "max_loopbacks": 3},  # spec: at most 2 loop-backs
    {"arm": "ares-blue-single", "sample_n": "3"},  # strict: no string coercion
    {"arm": "ares-blue-single", "tools": ["retest"]},  # extra=forbid
    {"comment_policy": "raw"},  # arm is required
])
def test_bad_values_are_rejected(tmp_path: Path, bad: dict[str, Any]) -> None:
    with pytest.raises(ConfigError, match="invalid Blue config"):
        load_config(_write(tmp_path, bad))


@pytest.mark.parametrize("text", ["- arm: ares-blue-single\n", "just text\n", ""])
def test_non_mapping_files_are_rejected(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError, match="YAML mapping"):
        load_config(_write(tmp_path, text))


def test_missing_and_malformed_files_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "missing.yaml")
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(_write(tmp_path, "arm: [unclosed\n"))


def test_the_four_dev_screen_files_load() -> None:
    files = sorted(p.name for p in DEV_SCREEN.glob("*.yaml"))
    assert files == ["phased.yaml", "sample.yaml", "single.yaml", "sweep.yaml"]
    cfgs = {p.stem: load_config(p) for p in DEV_SCREEN.glob("*.yaml")}
    assert {c.arm for c in cfgs.values()} == set(ARM_NAMES)
    assert all(c.arm == f"ares-blue-{name}" for name, c in cfgs.items())
    assert all(c.comment_policy == "raw" for c in cfgs.values())
    assert (cfgs["sample"].sample_n, cfgs["sample"].ranker_reserve) == (3, RankerReserve())


def test_a_config_cannot_choose_the_model() -> None:
    """QA-f (fixed by M1-fix 4): BlueConfig has no model field, so an arm can never
    run a model other than the evaluator's (the mismatch is refused at load time)."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="model_name"):
        BlueConfig.model_validate({"arm": "ares-blue-single", "model_name": "cfg/model"})
    assert not hasattr(BlueConfig(arm="ares-blue-single"), "resolved_model")
