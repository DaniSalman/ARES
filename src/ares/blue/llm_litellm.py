"""The production :class:`~ares.blue.loop.LLMBackend`: ``langchain-litellm`` (ADR 0004).

``ChatLiteLLMBackend`` reaches any provider through ``ChatLiteLLM`` on the
existing ``litellm`` dependency. It is the only ARES module that imports
langchain. Tests only construct it and exercise the pure message conversions;
no model is ever called in CI.

Importing ``litellm`` normally fetches a model price map from the internet. This
module sets ``LITELLM_LOCAL_MODEL_COST_MAP=True`` (unless the caller set it) before
the first import, so pricing uses the copy bundled with litellm and importing the
backend opens no connection. It also sets ``litellm.suppress_debug_info`` so an
unpriced or unknown model does not print litellm's "Provider List" banner to stdout.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Mapping, Sequence
from typing import Any

from ares.blue.loop import LLMReply, Message, ToolCall, response_identity

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from langchain_core.messages import (  # noqa: E402 - after the cost-map switch
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)


def to_langchain(messages: Sequence[Message]) -> list[BaseMessage]:
    """Loop messages (system/user/assistant/tool dicts) as langchain messages."""
    out: list[BaseMessage] = []
    for m in messages:
        role, content = m["role"], m.get("content") or ""
        if role == "system":
            out.append(SystemMessage(content=content))
        elif role == "user":
            out.append(HumanMessage(content=content))
        elif role == "assistant":
            calls = [{"id": c["id"], "name": c["name"], "args": c["args"], "type": "tool_call"}
                     for c in m.get("tool_calls") or []]
            out.append(AIMessage(content=content, tool_calls=calls))
        elif role == "tool":
            out.append(ToolMessage(content=content, tool_call_id=m["tool_call_id"],
                                   name=m.get("name")))
        else:
            raise ValueError(f"unknown message role {role!r}")
    return out


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts = [p.get("text", "") if isinstance(p, Mapping) else str(p) for p in content or []]
    return "".join(parts)


def _litellm() -> Any:
    """``litellm``, imported quietly (no "Provider List" stdout banner)."""
    import litellm

    litellm.suppress_debug_info = True
    return litellm


@functools.lru_cache(maxsize=64)
def mapped_max_output(model: str) -> int | None:
    """The model's output-token maximum in litellm's offline map, None if unmapped.

    The map is the bundled copy (``ares/__init__.py`` sets
    ``LITELLM_LOCAL_MODEL_COST_MAP``), so the lookup never fetches anything.
    """
    try:
        info = _litellm().get_model_info(model)
        value = info.get("max_output_tokens") or info.get("max_tokens")
        return int(value) if value else None
    except Exception:  # noqa: BLE001 - an unmapped model is simply not in the map
        return None


def model_max_output(model: str) -> int:
    """The model's output-token maximum from litellm's offline map (else the default)."""
    from ares.blue.loop import DEFAULT_MAX_OUTPUT_TOKENS

    mapped = mapped_max_output(model)
    return mapped if mapped is not None else DEFAULT_MAX_OUTPUT_TOKENS


def cost_usd(model: str, tokens_in: int, tokens_out: int, tokens_cached: int = 0) -> float:
    """litellm's price for the call, or 0.0 when the model is not priced.

    ``tokens_in`` includes ``tokens_cached`` (as in langchain's usage metadata);
    litellm bills the cached part at the model's cache-read rate when it has one.
    """
    try:
        prompt, completion = _litellm().cost_per_token(
            model=model, prompt_tokens=tokens_in, completion_tokens=tokens_out,
            cache_read_input_tokens=min(tokens_cached, tokens_in))
        return float(prompt) + float(completion)
    except Exception:  # noqa: BLE001 - unknown models are simply unpriced
        return 0.0


def from_langchain(ai: AIMessage, model: str) -> LLMReply:
    """A langchain ``AIMessage`` as an :class:`LLMReply` (usage and cost included)."""
    usage: Mapping[str, Any] = ai.usage_metadata or {}
    tokens_in = int(usage.get("input_tokens", 0) or 0)
    tokens_out = int(usage.get("output_tokens", 0) or 0)
    details: Mapping[str, Any] = usage.get("input_token_details") or {}
    cached = int(details.get("cache_read", 0) or 0)
    calls = [ToolCall(id=tc.get("id") or "", name=tc["name"], args=dict(tc.get("args") or {}))
             for tc in ai.tool_calls]
    for bad in ai.invalid_tool_calls:  # unparseable JSON arguments (QA-n): never dropped
        raw = str(bad.get("args") or "")
        problem = str(bad.get("error") or "invalid arguments")
        calls.append(ToolCall(id=bad.get("id") or "", name=bad.get("name") or "", args={},
                              error=f"{problem}; raw arguments: {raw[:200]!r}"))
    meta: Mapping[str, Any] = ai.response_metadata or {}
    return LLMReply(text=_text(ai.content), tool_calls=calls, tokens_in=tokens_in,
                    tokens_out=tokens_out, tokens_cached=cached,
                    cost_usd=cost_usd(model, tokens_in, tokens_out, cached),
                    response_model=str(meta.get(RESPONSE_MODEL_KEY) or ""),
                    system_fingerprint=str(meta.get(FINGERPRINT_KEY) or ""))


RESPONSE_MODEL_KEY = "ares_response_model"
FINGERPRINT_KEY = "ares_system_fingerprint"


@functools.cache
def _recording_chat_class() -> type:
    """``ChatLiteLLM`` that keeps the provider's ``response.model`` and
    ``system_fingerprint`` (langchain-litellm overwrites ``model_name`` with the
    requested name) in each message's ``response_metadata``."""
    from langchain_litellm import ChatLiteLLM

    class RecordingChatLiteLLM(ChatLiteLLM):  # type: ignore[misc]
        def _create_chat_result(self, response: Any, **params: Any) -> Any:
            result = super()._create_chat_result(response, **params)
            model, fingerprint = response_identity(response)
            for gen in result.generations:
                gen.message.response_metadata[RESPONSE_MODEL_KEY] = model
                gen.message.response_metadata[FINGERPRINT_KEY] = fingerprint
            return result

    return RecordingChatLiteLLM


class ChatLiteLLMBackend:
    """``LLMBackend`` over ``langchain_litellm.ChatLiteLLM``."""

    def __init__(self, model_name: str, temperature: float = 0.7, *,
                 max_output_tokens: int | None = None, **kwargs: Any) -> None:
        _litellm()
        if not model_name:
            raise ValueError("a model name is required (e.g. ARES_MODEL_NAME)")
        self.model_name = model_name
        self.temperature = temperature
        # the loop clamps every call's max_tokens to this (a provider 400s above it)
        self.max_output_tokens = (max_output_tokens if max_output_tokens is not None
                                  else model_max_output(model_name))
        # N2: no hidden retries (litellm's num_retries, ChatLiteLLM's tenacity loop):
        # every attempt is the evaluator's, so each one is counted and paid for once.
        model_kwargs = {**dict(kwargs.pop("model_kwargs", {}) or {}), "num_retries": 0}
        kwargs.setdefault("max_retries", 1)  # tenacity stop_after_attempt(1): one try
        self._chat = _recording_chat_class()(model=model_name, temperature=temperature,
                                 model_kwargs=model_kwargs, **kwargs)

    def complete(
        self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]],
        *, max_tokens: int | None = None, timeout: float | None = None,
    ) -> LLMReply:
        model: Any = self._chat
        extra: dict[str, Any] = {k: v for k, v in (("max_tokens", max_tokens),
                                                   ("timeout", timeout)) if v is not None}
        if tool_schemas:
            model = self._chat.bind_tools([dict(t) for t in tool_schemas], **extra)
        elif extra:
            model = self._chat.bind(**extra)
        from ares.blue.privacy import no_langsmith

        with no_langsmith():
            ai = model.invoke(to_langchain(messages))
        return from_langchain(ai, self.model_name)
