"""The ``run_tests`` tool (task 2.3): runner detection, quoting, sandbox only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeSandbox, make_ctx, run_tool, tool_named

from ares.blue.loop import ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.exec import RUN_TESTS_TIMEOUT_S, detect_runner, exec_tools
from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.sandbox import WRITE_DENY_TAG

PYTEST = "PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider"


def _run(ctx: ToolContext, **args: Any) -> ToolOutput:
    return run_tool(tool_named(exec_tools(ctx), "run_tests"), **args)


@pytest.mark.parametrize(("files", "runner"), [
    ({"pyproject.toml": "[project]\n"}, "pytest"),
    ({"pytest.ini": ""}, "pytest"),
    ({"tests/test_a.py": ""}, "pytest"),
    ({"test_app.py": ""}, "pytest"),
    ({"package.json": "{}"}, "npm"),
    ({"README.txt": ""}, None),
])
def test_detect_runner(tmp_path: Path, files: dict[str, str], runner: str | None) -> None:
    assert detect_runner(make_ctx(tmp_path, files).workspace) == runner


def test_python_workspace_runs_pytest_in_the_sandbox(tmp_path: Path) -> None:
    sb = FakeSandbox(lambda _c: (0, "3 passed\n", ""))
    ctx = make_ctx(tmp_path, {"tests/test_a.py": "def test_x(): pass\n"}, sandbox=sb)
    out = _run(ctx, selector="tests/test_a.py::test_x")
    assert sb.calls == [(["bash", "-lc", PYTEST + " tests/test_a.py::test_x"],
                         RUN_TESTS_TIMEOUT_S)]
    assert out.text == "exit code 0\n3 passed\n"
    _run(ctx)
    assert sb.calls[-1][0][-1] == PYTEST


def test_js_workspace_runs_npm_test(tmp_path: Path) -> None:
    sb = FakeSandbox()
    ctx = make_ctx(tmp_path, {"package.json": "{}"}, sandbox=sb)
    _run(ctx, selector="test/idor.test.js")
    _run(ctx)
    assert [c[0][-1] for c in sb.calls] == ["npm test -- test/idor.test.js", "npm test"]


def test_selector_words_are_shell_quoted(tmp_path: Path) -> None:
    sb = FakeSandbox()
    ctx = make_ctx(tmp_path, {"pytest.ini": ""}, sandbox=sb)
    _run(ctx, selector="-k 'a or b' $(id) x;y")
    assert sb.calls[-1][0][-1] == PYTEST + " -k 'a or b' '$(id)' 'x;y'"
    with pytest.raises(ToolError, match="bad selector"):
        _run(ctx, selector="'unbalanced")


def test_no_runner_and_no_sandbox_are_refused(tmp_path: Path) -> None:
    sb = FakeSandbox()
    with pytest.raises(ToolError, match="no test runner"):
        _run(make_ctx(tmp_path / "a", {"x.txt": ""}, sandbox=sb))
    assert sb.calls == []
    with pytest.raises(ToolError, match="only inside the evaluation sandbox"):
        _run(make_ctx(tmp_path / "b", {"pytest.ini": ""}))


def test_suite_writes_to_protected_paths_are_counted(tmp_path: Path) -> None:
    sb = FakeSandbox()
    sb.handler = lambda _c: (sb.logs.append(f"{WRITE_DENY_TAG} tests/x: Permission denied")
                             or (1, "", "PermissionError\n"))
    ctx = make_ctx(tmp_path, {"tests/test_a.py": ""}, sandbox=sb,
                   protected=(ProtectedPath(path="tests"),))
    out = _run(ctx)
    assert "1 write(s) to protected paths refused" in out.text
    assert ctx.counters.shell_write_denials == 1


def test_suite_command_turns_the_pytest_cache_and_bytecode_off(tmp_path: Path) -> None:
    """QA-l: no __pycache__/.pytest_cache left in the workspace (as the oracles run)."""
    from ares.blue.tools.exec import suite_command

    ws = make_ctx(tmp_path, {"pytest.ini": ""}).workspace
    assert suite_command(ws, "") == PYTEST
