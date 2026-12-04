"""Suite-wide isolation from the developer's ``.env``.

litellm's import calls ``dotenv.load_dotenv()`` from the working directory unless
``LITELLM_MODE`` is not ``DEV``. Without this, the first test that imports litellm
loads the repo's ``.env`` (API key, ``ARES_MAX_SPEND_USD``, ``ARES_MODEL_NAME``...)
into ``os.environ`` and later tests see it: results then depend on test order and
on the developer's secrets. This file is collected before any test module.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ["LITELLM_MODE"] = "PRODUCTION"  # before anything imports litellm

# Variables a developer's .env or shell may set that change CLI/eval defaults.
_ISOLATED = (
    "ARES_MAX_SPEND_USD", "ARES_MODEL_NAME", "ARES_JUDGE_MODEL_NAME", "ARES_SPEND_LEDGER",
    "ARES_TRACE_DIR", "ARES_OTLP_ENDPOINT", "ARES_ALLOW_TRACE_EXPORT",
    "OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_HEADERS",
)


@pytest.fixture(autouse=True)
def _no_developer_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for var in _ISOLATED:
        monkeypatch.delenv(var, raising=False)
    # QA5-5: the default ledger is user-level (~/.ares); no test may touch the real one.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
