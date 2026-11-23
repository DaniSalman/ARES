"""BlueConfig and ``configs/blue/`` (task 3.3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from ares.blue.config import ARM_NAMES, BlueConfig, ConfigError, load_config

REPO = Path(__file__).resolve().parents[2]
DEV_SCREEN = REPO / "configs" / "blue" / "dev-screen"


def _write(tmp_path: Path, data: Any) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data) if not isinstance(data, str) else data, encoding="utf-8")
    return p


def test_valid_config_loads_with_defaults(tmp_path: Path) -> None:
    cfg = load_config(_write(tmp_path, {"arm": "ares-blue-single"}))
    assert cfg == BlueConfig(arm="ares-blue-single")
    assert (cfg.comment_policy, cfg.model_name, cfg.temperature) == ("raw", "", 0.0)
    assert (cfg.sample_n, cfg.ranker_reserve, cfg.max_loopbacks) == (3, 0.10, 2)


def test_full_config_loads(tmp_path: Path) -> None:
    data = {"arm": "ares-blue-sample", "comment_policy": "stripped-first",
            "model_name": "openai/gpt-4o", "temperature": 0.7, "sample_n": 5,
            "ranker_reserve": 0.2, "max_loopbacks": 1}
    assert load_config(_write(tmp_path, data)).model_dump() == data


@pytest.mark.parametrize("bad", [
    {"arm": "ares-blue-fpq"},  # v2 arm: not a v1 dev-screen arm
    {"arm": "baseline-harness"},
    {"arm": "ares-blue-single", "comment_policy": "loose"},
    {"arm": "ares-blue-single", "temperature": -0.1},
    {"arm": "ares-blue-single", "temperature": 2.5},
    {"arm": "ares-blue-sample", "sample_n": 0},
    {"arm": "ares-blue-sample", "ranker_reserve": 1.0},
    {"arm": "ares-blue-sample", "ranker_reserve": -0.1},
    {"arm": "ares-blue-phased", "max_loopbacks": -1},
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
    assert all(c.comment_policy == "raw" and c.temperature == 0.0 for c in cfgs.values())
    assert all(c.model_name == "" for c in cfgs.values())  # one model for every arm
    assert (cfgs["sample"].sample_n, cfgs["sample"].ranker_reserve) == (3, 0.10)


def test_resolved_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARES_MODEL_NAME", raising=False)
    cfg = BlueConfig(arm="ares-blue-single")
    with pytest.raises(ValueError, match="no Blue model"):
        cfg.resolved_model()
    monkeypatch.setenv("ARES_MODEL_NAME", "env/model")
    assert cfg.resolved_model() == "env/model"
    assert cfg.resolved_model("ctx/model") == "ctx/model"
    assert BlueConfig(arm="ares-blue-single", model_name="cfg/model").resolved_model(
        "ctx/model") == "cfg/model"
