"""Tests for the model-client seam — parsing, with an injected fake transport."""

import json

from ares.red.model import ModelClient, ToolCall

_ARGS = {"command": "curl -s http://127.0.0.1:4001/api/documents/2", "target": "127.0.0.1"}


def _tool_call_response(**_kwargs):
    # OpenAI/LiteLLM-shaped response carrying a tool call.
    return {
        "choices": [
            {
                "message": {
                    "content": "Probing the documents endpoint.",
                    "tool_calls": [
                        {"function": {"name": "run_command", "arguments": json.dumps(_ARGS)}}
                    ],
                }
            }
        ]
    }


def test_seam_parses_tool_call() -> None:
    client = ModelClient(model="fake", completion_fn=_tool_call_response)
    reply = client.complete(messages=[{"role": "user", "content": "go"}], tools=[])
    assert reply.tool_call == ToolCall(name="run_command", arguments=_ARGS)
    assert reply.text == "Probing the documents endpoint."


def test_seam_text_only() -> None:
    def _text(**_k):
        return {"choices": [{"message": {"content": "done", "tool_calls": None}}]}

    client = ModelClient(model="fake", completion_fn=_text)
    reply = client.complete(messages=[], tools=[])
    assert reply.tool_call is None
    assert reply.text == "done"
