"""The toolkit builder (tasks 2.1-2.5): tool families from ``RemediationTask.tools``."""

from __future__ import annotations

from pathlib import Path

import pytest
from bluefakes import FakeRetest, make_ctx

from ares.blue.tools import toolkit
from ares.eval.blue.protocol import BASE_TOOLS


def test_base_families_map_to_tools_and_submit_is_always_offered(tmp_path: Path) -> None:
    tools = toolkit(make_ctx(tmp_path))
    assert sorted(tools) == ["edit", "list", "read", "run_tests", "search", "shell", "submit",
                             "write"]
    assert {t.kind for t in tools.values()} == set(tools)  # trace kind = tool name


def test_retest_family_adds_retest(tmp_path: Path) -> None:
    tools = toolkit(make_ctx(tmp_path, tools=BASE_TOOLS | {"retest"}), FakeRetest())
    assert "retest" in tools and tools["retest"].kind == "retest"


def test_code_graph_is_refused_until_built(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="code_graph"):
        toolkit(make_ctx(tmp_path, tools=BASE_TOOLS | {"code_graph"}))
