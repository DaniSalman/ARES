"""LangSmith egress guard (M1 fix 13, QA-p): ``ares`` forces tracing off and
``no_langsmith`` disables it around the graph run and each model call."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from ares.blue.privacy import langsmith_allowed, no_langsmith

VARS = ("LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2")


def _env_after_import(**env: str) -> dict[str, str]:
    clean = {k: v for k, v in os.environ.items() if k not in (*VARS, "ARES_ALLOW_LANGSMITH")}
    probe = ("import os, json, ares\n"
             f"print(json.dumps({{k: os.environ.get(k) for k in {VARS!r}}}))")
    res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,  # noqa: S603
                         timeout=60, check=True, env={**clean, **env})
    import json

    return json.loads(res.stdout)


def test_importing_ares_forces_tracing_off() -> None:
    on = {v: "true" for v in VARS}
    assert set(_env_after_import(**on).values()) == {"false"}


def test_ares_allow_langsmith_opts_in() -> None:
    env = _env_after_import(LANGCHAIN_TRACING_V2="true", ARES_ALLOW_LANGSMITH="1")
    assert env["LANGCHAIN_TRACING_V2"] == "true" and env["LANGSMITH_TRACING"] is None


def test_no_langsmith_disables_tracing_inside_the_block(monkeypatch: pytest.MonkeyPatch) -> None:
    from langsmith.run_helpers import get_tracing_context

    monkeypatch.delenv("ARES_ALLOW_LANGSMITH", raising=False)
    assert not langsmith_allowed()
    with no_langsmith():
        assert get_tracing_context()["enabled"] is False
    monkeypatch.setenv("ARES_ALLOW_LANGSMITH", "1")
    with no_langsmith():
        assert get_tracing_context()["enabled"] is not False
