"""QA (M1): the Blue code stays offline whatever the import order or environment.

Each probe runs in a fresh interpreter with every socket entry point replaced by
a function that records the attempt and raises, so nothing ever leaves the host.
Tests marked ``xfail(strict=True, reason="QA-<n>")`` demonstrate a reported bug.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

BLOCK = """
import socket
attempts = []
def boom(*a, **k):
    attempts.append(a)
    raise OSError("network disabled in test")
socket.socket.connect = boom
socket.socket.connect_ex = boom
socket.create_connection = boom
socket.getaddrinfo = boom
"""

ISOLATE = ("LITELLM_LOCAL_MODEL_COST_MAP", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING",
           "LANGCHAIN_API_KEY", "LANGSMITH_API_KEY", "LANGCHAIN_ENDPOINT", "LANGSMITH_ENDPOINT")


def _attempts(body: str, **env: str) -> int:
    clean = {k: v for k, v in os.environ.items() if k not in ISOLATE}
    res = subprocess.run([sys.executable, "-c", BLOCK + body + "\nprint(len(attempts))\n"],  # noqa: S603
                         capture_output=True, text=True, timeout=180, check=False,
                         env={**clean, **env})
    assert res.returncode == 0, res.stderr[-2000:]
    return int(res.stdout.strip().splitlines()[-1])


# --------------------------------------------------------------------------- #
# litellm price map: offline only if ares.blue.llm_litellm is imported first
# --------------------------------------------------------------------------- #


def test_control_backend_first_then_litellm_is_offline() -> None:
    assert _attempts("import ares.blue.llm_litellm\nimport litellm\n") == 0


@pytest.mark.xfail(strict=True, reason="QA-o: LITELLM_LOCAL_MODEL_COST_MAP is set only when "
                   "ares.blue.llm_litellm is imported; any earlier `import litellm` (e.g. "
                   "ares.judge's lazy import) fetches the remote price map")
def test_importing_ares_then_litellm_is_offline() -> None:
    # What ares.judge.judge._litellm_completion does before any Blue import.
    assert _attempts("import ares.judge.judge\nimport litellm\n"
                     "import ares.blue.llm_litellm\n") == 0


# --------------------------------------------------------------------------- #
# LangSmith: LangGraph traces the BlueLoop graph when the env asks for it
# --------------------------------------------------------------------------- #

LOOP = """
from pydantic import BaseModel
from ares.blue.loop import BlueLoop, BlueTool, BudgetMeter, FakeLLM, LLMReply, ToolOutput
from ares.blue.loop import tool_call
from ares.eval.blue.protocol import Budget
class A(BaseModel):
    text: str = ""
sub = BlueTool("submit", "submit", "end", A, lambda a: ToolOutput(text="ok"))
llm = FakeLLM([LLMReply(tool_calls=[tool_call("submit", {"text": "WORKSPACE-CODE"})])])
meter = BudgetMeter(Budget(max_tokens=100, max_tool_calls=5, max_wall_s=60))
BlueLoop(llm, [sub], meter).run("system", [{"role": "user", "content": "report"}], [])
from langchain_core.tracers.langchain import wait_for_all_tracers
wait_for_all_tracers()
"""


def test_control_the_loop_is_offline_without_tracing_env() -> None:
    assert _attempts(LOOP) == 0


@pytest.mark.xfail(strict=True, reason="QA-p: with LANGCHAIN_TRACING_V2/LANGSMITH_TRACING set, "
                   "LangGraph ships the loop state (prompts, tool args, code) to LangSmith")
def test_the_loop_stays_offline_with_langsmith_tracing_env() -> None:
    assert _attempts(LOOP, LANGCHAIN_TRACING_V2="true", LANGSMITH_TRACING="true",
                     LANGSMITH_API_KEY="lsv2_fake_key_for_test") == 0
