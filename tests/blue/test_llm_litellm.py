"""The langchain-litellm backend (task 3.2b, ADR 0004). No model is ever called.

Only construction and the pure message conversions are exercised, plus checks
that this is the only module importing langchain and that importing and
constructing it opens no network connection.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from ares.blue.llm_litellm import ChatLiteLLMBackend, from_langchain, to_langchain

SRC = Path(__file__).resolve().parents[2] / "src" / "ares"


def test_construction_only() -> None:
    backend = ChatLiteLLMBackend("openai/gpt-4o-mini", temperature=0.0)
    assert backend.model_name == "openai/gpt-4o-mini" and backend.temperature == 0.0
    assert ChatLiteLLMBackend("openai/gpt-4o-mini").temperature == 0.7  # the shared default


def test_construction_needs_a_model_name() -> None:
    with pytest.raises(ValueError, match="model name"):
        ChatLiteLLMBackend("")


def test_messages_round_trip_to_langchain() -> None:
    msgs = to_langchain([
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "name": "read", "args": {"path": "app.py"}}]},
        {"role": "tool", "tool_call_id": "call_1", "name": "read", "content": "1| x"},
    ])
    assert [type(m) for m in msgs] == [SystemMessage, HumanMessage, AIMessage, ToolMessage]
    ai, tool = msgs[2], msgs[3]
    assert isinstance(ai, AIMessage) and ai.tool_calls[0]["args"] == {"path": "app.py"}
    assert isinstance(tool, ToolMessage) and tool.tool_call_id == "call_1"


def test_ai_message_becomes_an_llm_reply() -> None:
    ai = AIMessage(content=[{"type": "text", "text": "looking"}],
                   tool_calls=[{"id": "c9", "name": "search", "args": {"pattern": "eval"}}],
                   usage_metadata={"input_tokens": 1000, "output_tokens": 50, "total_tokens": 1050,
                                   "input_token_details": {"cache_read": 400}})
    reply = from_langchain(ai, "openai/gpt-4o-mini")
    assert reply.text == "looking"
    assert reply.tool_calls == [{"id": "c9", "name": "search", "args": {"pattern": "eval"}}]
    assert (reply.tokens_in, reply.tokens_out, reply.tokens_cached) == (1000, 50, 400)
    assert reply.cost_usd > 0  # priced from litellm's bundled map
    assert from_langchain(AIMessage(content="x"), "no-such/model").cost_usd == 0.0


def test_only_this_module_imports_langchain() -> None:
    pattern = re.compile(r"^\s*(from|import)\s+langchain", re.M)
    users = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
                   if pattern.search(p.read_text(encoding="utf-8")))
    assert users == ["blue/llm_litellm.py"]


def test_import_and_construction_open_no_connection() -> None:
    probe = (
        "import socket, os\n"
        "os.environ.pop('LITELLM_LOCAL_MODEL_COST_MAP', None)\n"
        "attempts = []\n"
        "def boom(*a, **k):\n"
        "    attempts.append(a)\n"
        "    raise OSError('network disabled in test')\n"
        "socket.socket.connect = boom\n"
        "socket.socket.connect_ex = boom\n"
        "socket.create_connection = boom\n"
        "socket.getaddrinfo = boom\n"
        "from ares.blue.llm_litellm import ChatLiteLLMBackend\n"
        "ChatLiteLLMBackend('openai/gpt-4o-mini')\n"
        "print(len(attempts))\n"
    )
    res = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,  # noqa: S603
                         timeout=120, check=False)
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip().splitlines()[-1] == "0"


# --------------------------------------------------------------------------- #
# M1 fix 6: the output cap reaches the provider call; a prompt that cannot fit
# never opens a connection
# --------------------------------------------------------------------------- #


class _RecordingChat:
    """Stands in for ``ChatLiteLLM``: records bind kwargs, never calls a model."""

    def __init__(self) -> None:
        self.bound: list[dict[str, Any]] = []

    def bind_tools(self, tools: list[dict[str, Any]], **kwargs: Any) -> _RecordingChat:
        self.bound.append({"tools": len(tools), **kwargs})
        return self

    def bind(self, **kwargs: Any) -> _RecordingChat:
        self.bound.append(kwargs)
        return self

    def invoke(self, _messages: Any) -> AIMessage:
        return AIMessage(content="ok")


def test_max_tokens_is_bound_on_the_provider_call() -> None:
    backend = ChatLiteLLMBackend("openai/gpt-4o-mini")
    chat = _RecordingChat()
    backend._chat = chat  # type: ignore[assignment]
    schema = {"type": "function", "function": {"name": "t", "parameters": {}}}
    backend.complete([{"role": "user", "content": "hi"}], [schema], max_tokens=123)
    backend.complete([{"role": "user", "content": "hi"}], [], max_tokens=7)
    backend.complete([{"role": "user", "content": "hi"}], [])
    backend.complete([{"role": "user", "content": "hi"}], [schema], max_tokens=5, timeout=9.5)
    assert chat.bound == [{"tools": 1, "max_tokens": 123}, {"max_tokens": 7},
                          {"tools": 1, "max_tokens": 5, "timeout": 9.5}]  # fix 8: timeout


def test_loop_over_the_real_backend_stops_before_any_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import socket

    from bluefakes import echo_tool, exit_tool

    from ares.blue.loop import BlueLoop, BudgetMeter
    from ares.eval.blue.protocol import Budget

    attempts: list[Any] = []

    def boom(*a: Any, **_k: Any) -> Any:
        attempts.append(a)
        raise OSError("network disabled in test")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    meter = BudgetMeter(Budget(max_tokens=20, max_tool_calls=5, max_wall_s=60.0))
    loop = BlueLoop(ChatLiteLLMBackend("openai/gpt-4o-mini"), [echo_tool(), exit_tool()], meter)
    out = loop.run("a system prompt far longer than twenty tokens " * 3, [], ["echo"])
    assert out.stopped_by == "budget" and "next prompt" in out.reason
    assert attempts == [] and meter.usage.llm_calls == 0



def test_malformed_tool_calls_are_not_silently_dropped() -> None:
    ai = AIMessage(content="", invalid_tool_calls=[{
        "id": "c1", "name": "edit", "args": '{"path": "app.py", "old": ', "error": "bad json",
        "type": "invalid_tool_call"}])
    reply = from_langchain(ai, "no-such/model")
    assert reply.tool_calls or "edit" in reply.text
    (call,) = reply.tool_calls  # QA-n: kept, marked with the problem
    assert call["name"] == "edit" and call["args"] == {} and "bad json" in call["error"]
    assert '{"path": "app.py", "old": ' in call["error"]


def test_cached_input_tokens_are_priced_at_the_cache_rate() -> None:
    """input_tokens includes cache_read; the cached part costs less (offline price map)."""
    from ares.blue.llm_litellm import cost_usd

    full = cost_usd("gpt-4o", 1000, 0)
    half = cost_usd("gpt-4o", 1000, 0, tokens_cached=500)
    assert full > 0 and 0 < half < full
    usage = {"input_tokens": 1000, "output_tokens": 0, "total_tokens": 1000,
             "input_token_details": {"cache_read": 500}}
    reply = from_langchain(AIMessage(content="", usage_metadata=usage), "gpt-4o")
    assert reply.tokens_cached == 500 and reply.cost_usd == pytest.approx(half)
    assert cost_usd("not-a-real-provider/model-x", 10, 10, 5) == 0.0


def test_unknown_model_prints_no_provider_list_banner() -> None:
    """litellm's "Provider List" stdout banner is suppressed (child process, clean stdout)."""
    code = ("from ares.blue.llm_litellm import cost_usd\n"
            "assert cost_usd('no-such-model-xyz', 10, 10) == 0.0\n")
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,  # noqa: S603
                          timeout=120, env={**os.environ,
                                            "LITELLM_LOCAL_MODEL_COST_MAP": "True"})
    assert proc.returncode == 0, proc.stderr
    assert "Provider List" not in proc.stdout + proc.stderr



def test_output_maximum_comes_from_the_offline_model_map() -> None:
    """M1-fix2 N0: deepseek-chat caps output at 8192; the backend says so (no network)."""
    from ares.blue.llm_litellm import model_max_output

    assert 0 < model_max_output("deepseek/deepseek-chat") <= 8192
    assert model_max_output("no-such-provider/model-zzz") == 4096
    assert ChatLiteLLMBackend("deepseek/deepseek-chat").max_output_tokens <= 8192
    assert ChatLiteLLMBackend("deepseek/deepseek-chat",
                              max_output_tokens=1000).max_output_tokens == 1000


def test_no_hidden_retries() -> None:
    """N2: litellm's num_retries is 0 and ChatLiteLLM makes one attempt per call."""
    backend = ChatLiteLLMBackend("deepseek/deepseek-chat", model_kwargs={"top_k": 3})
    assert backend._chat.model_kwargs == {"top_k": 3, "num_retries": 0}  # noqa: SLF001
    assert backend._chat.max_retries == 1  # noqa: SLF001
    assert backend._chat._default_params["num_retries"] == 0  # noqa: SLF001
