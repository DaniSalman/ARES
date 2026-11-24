"""seed_backlog sends its token only to the GitHub API (semgrep finding, 2026-11-24)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _module():  # backlog/ is a script directory, not a package
    spec = importlib.util.spec_from_file_location("seed_backlog", ROOT / "backlog/seed_backlog.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("url", ["http://api.github.com/x", "https://api.github.com.evil.test/x",
                                 "https://evil.test/", "file:///etc/passwd"])
def test_a_url_outside_the_github_api_is_refused(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _module()
    opened: list[object] = []
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda *a, **k: opened.append(a))
    client = mod.GitHub("t", "o/r")
    with pytest.raises(ValueError, match="refusing a request outside"):
        client._req("GET", url)
    assert opened == []
