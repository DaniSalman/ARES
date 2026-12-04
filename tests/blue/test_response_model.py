"""The model the provider says answered is recorded (``response_model``).

A model alias (e.g. ``deepseek/deepseek-chat``) can be remapped server-side, so
every LLM call keeps litellm's ``response.model`` and ``system_fingerprint``: on
the reply, the OTel span, the normalized trace and the run record. No model is
called here.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ares.blue.loop import BlueLoop, BlueTool, BudgetMeter, FakeLLM, LLMReply, response_identity
from ares.blue.loop import tool_call as tc
from ares.blue.tracing import RunTracer
from ares.eval.blue.protocol import Budget, RemediationResult
from ares.eval.blue.trace import NormalizedTrace, TraceEvent

RAW = {
    "id": "x", "object": "chat.completion", "created": 1, "model": "deepseek-v4-flash",
    "system_fingerprint": "fp_abc123",
    "choices": [{"index": 0, "finish_reason": "stop",
                 "message": {"role": "assistant", "content": "hi"}}],
    "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
}


@pytest.mark.parametrize(("resp", "want"), [
    ({"model": " deepseek-v4-flash ", "system_fingerprint": "fp_1"},
     ("deepseek-v4-flash", "fp_1")),
    (SimpleNamespace(model="m", system_fingerprint=None), ("m", "")),
    ({}, ("", "")),
    (SimpleNamespace(), ("", "")),
    ({"model": 3}, ("", "")),
])
def test_response_identity(resp: Any, want: tuple[str, str]) -> None:
    assert response_identity(resp) == want


def test_litellm_backend_keeps_the_returned_model() -> None:
    pytest.importorskip("langchain_litellm")
    from ares.blue.llm_litellm import ChatLiteLLMBackend, from_langchain

    backend = ChatLiteLLMBackend("deepseek/deepseek-chat")
    result = backend._chat._create_chat_result(RAW)
    msg = result.generations[0].message
    # langchain-litellm itself reports the requested name; ours keeps the answer's
    assert msg.response_metadata["model_name"] == "deepseek/deepseek-chat"
    reply = from_langchain(msg, backend.model_name)
    assert reply.response_model == "deepseek-v4-flash"
    assert reply.system_fingerprint == "fp_abc123"
    assert reply.tokens_in == 5 and reply.text == "hi"


def test_litellm_backend_complete_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("langchain_litellm")
    import litellm

    from ares.blue.llm_litellm import ChatLiteLLMBackend

    backend = ChatLiteLLMBackend("deepseek/deepseek-chat")
    monkeypatch.setattr(type(backend._chat), "completion_with_retry",
                        lambda self, **kw: litellm.ModelResponse(**RAW))
    reply = backend.complete([{"role": "user", "content": "hi"}], [])
    assert (reply.response_model, reply.system_fingerprint) == ("deepseek-v4-flash",
                                                               "fp_abc123")


def test_missing_identity_is_empty_not_the_requested_name() -> None:
    pytest.importorskip("langchain_litellm")
    from ares.blue.llm_litellm import ChatLiteLLMBackend, from_langchain

    backend = ChatLiteLLMBackend("deepseek/deepseek-chat")
    raw = {k: v for k, v in RAW.items() if k not in ("model", "system_fingerprint")}
    msg = backend._chat._create_chat_result(raw).generations[0].message
    reply = from_langchain(msg, backend.model_name)
    assert reply.response_model == "" and reply.system_fingerprint == ""


def _run(tmp_path: Path, replies: list[LLMReply]) -> NormalizedTrace:
    from pydantic import BaseModel

    class Done(BaseModel):
        note: str = ""

    submit = BlueTool(name="submit", kind="submit", description="finish", args_model=Done,
                      fn=lambda _a: "ok")
    tracer = RunTracer()
    meter = BudgetMeter(Budget(max_tokens=10_000, max_tool_calls=5, max_wall_s=60))
    BlueLoop(FakeLLM(replies, model_name="deepseek/deepseek-chat"), [submit], meter,
             tracer).run("system", [], [])
    return tracer.normalized("r", "a")


def test_span_and_trace_carry_the_response_model(tmp_path: Path) -> None:
    trace = _run(tmp_path, [LLMReply(tool_calls=[tc("submit", {})], tokens_in=3, tokens_out=1,
                                     response_model="deepseek-v4-flash",
                                     system_fingerprint="fp_abc123")])
    llm = [e for e in trace.events if e.kind == "llm_call"]
    assert len(llm) == 1
    assert (llm[0].response_model, llm[0].system_fingerprint) == ("deepseek-v4-flash",
                                                                 "fp_abc123")
    assert trace.response_identities() == (("deepseek-v4-flash",), ("fp_abc123",))
    path = tmp_path / "t.jsonl"
    trace.write(path)
    assert NormalizedTrace.read(path).response_identities() == trace.response_identities()


def test_silent_provider_leaves_the_span_attribute_unset(tmp_path: Path) -> None:
    tracer_trace = _run(tmp_path, [LLMReply(tool_calls=[tc("submit", {})], tokens_in=3)])
    assert tracer_trace.response_identities() == ((), ())


def test_old_trace_lines_still_parse() -> None:
    ev = TraceEvent.model_validate_json('{"step": 0, "ts": 1.0, "kind": "llm_call"}')
    assert ev.response_model == "" and ev.system_fingerprint == ""


def test_distinct_models_are_sorted_and_deduplicated() -> None:
    evs = tuple(TraceEvent(step=i, ts=0.0, kind="llm_call", response_model=m)
                for i, m in enumerate(["b", "a", "b", ""]))
    assert NormalizedTrace(run_id="r", arm="a", events=evs).response_identities() == (
        ("a", "b"), ())


def test_baseline_trajectory_keeps_the_response_model() -> None:
    from ares.eval.blue.arms.baseline import trajectory_to_trace

    msgs = [{"role": "assistant", "content": "x",
             "extra": {"usage": {"tokens_in": 2, "tokens_out": 1}, "timestamp": 1.0,
                       "ares_response_model": "deepseek-v4-flash",
                       "ares_system_fingerprint": "fp_9"}}]
    trace = trajectory_to_trace(msgs, run_id="r")
    assert trace.response_identities() == (("deepseek-v4-flash",), ("fp_9",))


def test_run_record_gets_the_identities_from_the_trace(tmp_path: Path) -> None:
    from ares.eval.blue.run import _response_identities

    path = tmp_path / "t.jsonl"
    NormalizedTrace(run_id="r", arm="a", events=(
        TraceEvent(step=0, ts=0.0, kind="llm_call", response_model="deepseek-v4-flash",
                   system_fingerprint="fp_1"),)).write(path)
    got = _response_identities(RemediationResult(diff="", trace_path=path))
    assert got == {"response_models": ("deepseek-v4-flash",), "system_fingerprints": ("fp_1",)}
    assert _response_identities(RemediationResult(diff="")) == {}
    assert _response_identities(RemediationResult(diff="", trace_path=tmp_path / "none")) == {}
