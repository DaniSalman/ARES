"""How to run one target, and the caps of one game."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field


class GameConfig(BaseModel):
    """Everything target-specific lives here, so the verifier needs no code change."""

    target_url: str  # where the target listens, e.g. http://127.0.0.1:4801
    start_command: list[str]  # run in the source directory; gets PORT in its environment
    health_path: str = "/"
    test_command: list[str] | None = None  # the developers' tests; gets TARGET
    protected_paths: list[str] = Field(default_factory=lambda: ["tests/*", ".github/*"])

    startup_timeout_s: float = 10.0
    exploit_timeout_s: float = 15.0
    test_timeout_s: float = 120.0

    max_rounds: int = 5
    max_attempts_per_finding: int = 3
    max_sweeps: int = 1
    max_spend_usd: float | None = None
    blue_exposure: str = Field(default="blind", pattern="^(blind|known_exploit)$")

    @property
    def port(self) -> int:
        parsed = urlparse(self.target_url)
        if parsed.port is None:
            raise ValueError("target_url must include a port")
        return parsed.port


def load_config(path: Path) -> GameConfig:
    return GameConfig.model_validate(yaml.safe_load(path.read_text()))
