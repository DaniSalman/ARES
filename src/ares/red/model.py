"""Thin model-client seam over LiteLLM tool-calling (ADR-0001).

The Red agent talks to the model ONLY through this seam, so:
- the model/provider is swappable (an ADR-0001 experiment knob, set via
  ``ARES_RED_MODEL``), and
- tests can inject a fake transport and never import a real provider.

See docs/decisions/0001-red-agent-foundation.md.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# Provisional default (ADR-0001 / design D8): the skeleton needs *a* tool-calling
# model, not *the* model. Override with ARES_RED_MODEL; the real-run credential is
# the provider's usual env var (e.g. OPENAI_API_KEY / ANTHROPIC_API_KEY).
DEFAULT_MODEL = os.environ.get("ARES_RED_MODEL", "gpt-4o-mini")

CompletionFn = Callable[..., Any]


@dataclass(frozen=True)
class ToolCall:
    """A single tool/function call the model chose to make."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    """One model turn: free-text reasoning and/or a chosen tool call."""

    text: str | None
    tool_call: ToolCall | None
    # Thinking models (e.g. DeepSeek V4) return a chain-of-thought that must be
    # replayed on the assistant turn in subsequent calls; None for non-thinking models.
    reasoning_content: str | None = None


class ModelClient:
    """Wraps LiteLLM tool-calling behind one ``complete`` call.

    ``completion_fn`` is injectable: unit tests pass a fake and no provider stack
    is imported or called.
    """

    def __init__(
        self, model: str | None = None, *, completion_fn: CompletionFn | None = None
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self._completion_fn = completion_fn

    def _complete_raw(self, **kwargs: Any) -> Any:
        if self._completion_fn is not None:
            return self._completion_fn(**kwargs)
        import litellm  # lazy: keep the provider stack out of unit-test imports

        return litellm.completion(**kwargs)

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelReply:
        resp = self._complete_raw(
            model=self.model, messages=messages, tools=tools, tool_choice="auto"
        )
        message = _message_of(resp)
        tool_calls = message.get("tool_calls") or []
        if tool_calls:
            fn = tool_calls[0]["function"]
            raw_args = fn.get("arguments") or "{}"
            args = json.loads(raw_args or "{}") if isinstance(raw_args, str) else dict(raw_args)
            return ModelReply(
                text=message.get("content"),
                tool_call=ToolCall(name=fn["name"], arguments=args),
                reasoning_content=message.get("reasoning_content"),
            )
        return ModelReply(
            text=message.get("content"),
            tool_call=None,
            reasoning_content=message.get("reasoning_content"),
        )


def _message_of(resp: Any) -> dict[str, Any]:
    """Normalise a dict-shaped or object-shaped completion into a message dict."""
    choices = resp["choices"] if isinstance(resp, dict) else resp.choices
    choice0 = choices[0]
    message = choice0["message"] if isinstance(choice0, dict) else choice0.message
    if isinstance(message, dict):
        return message
    tool_calls = getattr(message, "tool_calls", None)
    normalised = None
    if tool_calls:
        normalised = [
            {"function": {"name": tc.function.name, "arguments": tc.function.arguments}}
            for tc in tool_calls
        ]
    return {
        "content": getattr(message, "content", None),
        "tool_calls": normalised,
        "reasoning_content": getattr(message, "reasoning_content", None),
    }
