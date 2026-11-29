"""``V2Config`` and the v2 config files (blue-v2-arms "v2 arm composition and configuration",
task 1.1). BlueConfig / ArmName stay untouched."""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.blue.config import (
    ARM_NAMES,
    V2_ARM_NAMES,
    BlueConfig,
    ConfigError,
    V2Config,
    load_config,
    load_v2_config,
)
from ares.eval.blue.cases import REPO_ROOT

V2_DIR = REPO_ROOT / "configs" / "blue" / "v2"


def test_the_two_shipped_files_load_with_the_design_defaults() -> None:
    plain = load_v2_config(V2_DIR / "ares-blue-v2.yaml")
    sweep = load_v2_config(V2_DIR / "ares-blue-v2-sweep.yaml")
    assert (plain.arm, sweep.arm) == ("ares-blue-v2", "ares-blue-v2-sweep")
    for c in (plain, sweep):
        assert c.guard and c.graph and c.graph_extractor == "auto"
        assert c.repo_map  # round-2 tuning, item 5: pre-seeded (it was off in round 1)
        assert c.read_many_max_items == 8 and c.family_threshold == 2
        assert c.comment_policy == "raw"
    assert sweep.sweep_query_cap == 4


def test_the_frozen_arm_names_and_blueconfig_are_unchanged() -> None:
    assert ARM_NAMES == ("ares-blue-single", "ares-blue-phased", "ares-blue-sweep",
                         "ares-blue-sample")
    assert set(V2_ARM_NAMES) == {"ares-blue-v2", "ares-blue-v2-sweep"}
    with pytest.raises(ValueError):
        BlueConfig.model_validate({"arm": "ares-blue-v2"})  # not a frozen-arm config
    assert load_config(REPO_ROOT / "configs/blue/ares-blue.yaml").arm == "ares-blue-single"


@pytest.mark.parametrize("key,value", [
    ("model", "deepseek-chat"), ("temperature", 0.7), ("max_tool_calls", 300),
    ("max_tokens", 5), ("max_wall_s", 10), ("max_retest_calls", 0), ("budget", {"x": 1}),
    ("reserve", 3), ("max_cost_usd", 0.5)])
def test_a_model_temperature_or_budget_field_is_rejected_and_named(key: str, value: object,
                                                                   tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=key):
        V2Config.model_validate({"arm": "ares-blue-v2", key: value})
    path = tmp_path / "bad.yaml"
    path.write_text(f"arm: ares-blue-v2\n{key}: {value!r}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=key):
        load_v2_config(path)


def test_unknown_keys_and_bad_values_are_rejected() -> None:
    for bad in ({"arm": "ares-blue-v2", "frobnicate": 1},
                {"arm": "ares-blue-v2", "read_many_max_items": 9},
                {"arm": "ares-blue-v2", "read_many_max_items": 0},
                {"arm": "ares-blue-v2", "graph_extractor": "magic"},
                {"arm": "ares-blue-v2", "family_threshold": 1},
                {"arm": "ares-blue-v2", "fast_fail_s": 1.0},  # a duration knob no longer exists
                {"arm": "ares-blue-v2", "comment_policy": "x"},
                {"arm": "ares-blue-sweep"}):
        with pytest.raises(ValueError):
            V2Config.model_validate(bad)


def test_switches_can_be_turned_off_and_the_config_is_frozen() -> None:
    c = V2Config(arm="ares-blue-v2", guard=False, graph=False, repo_map=True,
                 graph_extractor="regex")
    assert not c.guard and not c.graph and c.repo_map and c.graph_extractor == "regex"
    with pytest.raises(ValueError):
        c.guard = True  # type: ignore[misc]


def test_a_missing_or_non_mapping_file_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load_v2_config(tmp_path / "nope.yaml")
    bad = tmp_path / "list.yaml"
    bad.write_text("- 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="mapping"):
        load_v2_config(bad)
