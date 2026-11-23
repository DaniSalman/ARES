"""The Blue arm configuration, loaded from ``configs/blue/*.yaml`` (task 3.3).

Spec "Pre-declared champion selection": a configuration is an arm plus a
``comment_policy`` (and the arm's own knobs). The dev screen uses
``configs/blue/dev-screen/*.yaml``; the frozen champion is written to
``configs/blue/ares-blue.yaml`` by task 6.3, before the eval freeze tag.

``model_name`` may be left empty: the evaluator then supplies the same model to
every arm (``ArmContext.model_name``, else ``ARES_MODEL_NAME``), as the uniform
arm protocol requires. Optional tools (``retest``, ``code_graph``) are not part
of this configuration: they are toggled per experimental condition through
``RemediationTask.tools``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ares.blue.tools.base import CommentPolicy

ArmName = Literal["ares-blue-single", "ares-blue-phased", "ares-blue-sweep", "ares-blue-sample"]
ARM_NAMES: tuple[str, ...] = ArmName.__args__  # type: ignore[attr-defined]


class BlueConfig(BaseModel):
    """One ARES Blue configuration (arm, comment policy, model, arm knobs)."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    arm: ArmName
    comment_policy: CommentPolicy = "raw"
    model_name: str = ""  # empty: the evaluator's model (ArmContext / ARES_MODEL_NAME)
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    sample_n: int = Field(3, ge=1)  # ares-blue-sample: number of samples
    ranker_reserve: float = Field(0.10, ge=0.0, lt=1.0)  # ares-blue-sample: ranker's share
    max_loopbacks: int = Field(2, ge=0)  # phased / sweep: Verify -> Patch loop-backs

    def resolved_model(self, context_model: str = "") -> str:
        """The model to run: this config's, else the evaluator's, else ``ARES_MODEL_NAME``."""
        name = self.model_name or context_model or os.environ.get("ARES_MODEL_NAME", "")
        if not name:
            raise ValueError("no Blue model: set model_name, ArmContext.model_name or "
                             "ARES_MODEL_NAME")
        return name


class ConfigError(ValueError):
    """A Blue configuration file is missing, malformed or invalid."""


def load_config(path: str | Path) -> BlueConfig:
    """Load and validate one ``configs/blue/*.yaml`` file."""
    p = Path(path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"{p}: cannot read Blue config: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{p}: a Blue config must be a YAML mapping")
    try:
        return BlueConfig.model_validate(data)
    except ValueError as exc:
        raise ConfigError(f"{p}: invalid Blue config: {exc}") from exc
