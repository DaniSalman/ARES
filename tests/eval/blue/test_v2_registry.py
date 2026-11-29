"""The v2 arms are registered and selectable, and nothing frozen moved (task 1.4)."""

from __future__ import annotations

import hashlib
import json

import pytest

from ares.blue.config import V2Config
from ares.eval.blue import arms, select
from ares.eval.blue.arms import (
    FROZEN_REAL_ARMS,
    REAL_ARMS,
    V2_ARMS,
    ArmContext,
    arm_names,
    blue_config,
    config_identity,
    get_arm,
    v2_config,
)
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import BlueSystem

PINS = json.loads((REPO_ROOT / "configs/blue/v2/frozen-pins.json").read_text(encoding="utf-8"))


def test_both_v2_names_are_registered_and_selectable() -> None:
    assert V2_ARMS == ("ares-blue-v2", "ares-blue-v2-sweep")
    assert set(V2_ARMS) <= set(arm_names()) and set(V2_ARMS) <= set(REAL_ARMS)
    for name in V2_ARMS:
        arm = get_arm(name, ArmContext(model_name="m"))
        assert isinstance(arm, BlueSystem) and arm.name == name


def test_the_frozen_arm_list_and_champion_selection_order_are_unchanged() -> None:
    arms.register_champion()  # another test module may have replaced the registry (idempotent)
    assert FROZEN_REAL_ARMS == ("ares-blue-single", "ares-blue-phased", "ares-blue-sweep",
                                "ares-blue-sample")
    assert select.ARM_ORDER == ("ares-blue-single", "ares-blue-phased", "ares-blue-sweep",
                                "ares-blue-sample")
    assert not set(V2_ARMS) & set(select.ARM_ORDER)
    assert {"ares-blue", "baseline-harness", *FROZEN_REAL_ARMS} <= set(arm_names())


def test_the_champion_files_are_unchanged() -> None:
    for rel in ("configs/blue/ares-blue.yaml", "configs/blue/dev-screen/budget.yaml"):
        digest = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest()
        assert digest == PINS["files"][rel], rel
    assert (REPO_ROOT / "configs/blue/champion-justification.json").is_file()


def test_the_frozen_names_build_the_same_arms_as_before() -> None:
    for name in FROZEN_REAL_ARMS:
        arm = get_arm(name, ArmContext(model_name="m"))
        assert arm.name == name
        assert config_identity(name, {}).startswith(f"{name}/raw@")  # type: ignore[union-attr]


def test_v2_config_identity_names_policy_and_hash_and_tells_configs_apart() -> None:
    base = config_identity("ares-blue-v2", {})
    assert base is not None and base.startswith("ares-blue-v2/raw@")
    off = V2Config(arm="ares-blue-v2", guard=False)
    other = config_identity("ares-blue-v2", {"blue_configs": {"ares-blue-v2": off}})
    assert other != base and other.startswith("ares-blue-v2/raw@")
    spot = config_identity("ares-blue-v2-sweep", {"comment_policy": "spotlight"})
    assert spot is not None and spot.startswith("ares-blue-v2-sweep/spotlight@")


def test_a_v2_config_for_the_wrong_arm_or_a_frozen_arm_is_refused() -> None:
    wrong = V2Config(arm="ares-blue-v2-sweep")
    with pytest.raises(ValueError, match="is for"):
        v2_config("ares-blue-v2", {"blue_configs": {"ares-blue-v2": wrong}})
    with pytest.raises(ValueError):
        blue_config("ares-blue-v2", {})  # a v2 name is not a frozen-arm BlueConfig


def test_the_blue_config_directory_option_loads_the_v2_files() -> None:
    from ares.cli import _blue_configs

    loaded = _blue_configs(str(REPO_ROOT / "configs/blue/v2"))
    assert set(loaded) == set(V2_ARMS)
    assert all(isinstance(c, V2Config) for c in loaded.values())


def test_registry_module_still_registers_the_baseline() -> None:
    assert "baseline-harness" in arms.arm_names()


def test_the_registered_v2_names_build_the_real_arms() -> None:
    from ares.blue.arms.v2 import V2Arm
    from ares.blue.arms.v2_sweep import V2SweepArm

    assert isinstance(get_arm("ares-blue-v2", ArmContext(model_name="m")), V2Arm)
    assert isinstance(get_arm("ares-blue-v2-sweep", ArmContext(model_name="m")), V2SweepArm)
