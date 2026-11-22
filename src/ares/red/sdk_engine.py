"""The SDK-backed Red loop (ADR-0014): a ``RedEngine`` built on the OpenAI Agents SDK.

This module holds everything that touches ``openai-agents`` so the hand-rolled
``CustomReActEngine`` (the baseline) and its tests stay SDK-free:

- ``LiteLlmSdkModel`` — our OWN ``Model`` over the LiteLLM seam (``red/model.py``), so
  the backbone LLM is any LiteLLM model and the SDK's OpenAI provider is never consulted.
- ``_run_command_body`` / ``_emit_finding_body`` — plain, unit-testable action bodies that
  reuse ``GuardedRunner`` (scope-guarded) and the ``confirm()`` confirmer UNCHANGED. The
  ``@function_tool`` wrappers are thin shims over them.
- ``SdkReActEngine`` — the ``RedEngine`` implementation: SDK ``Agent`` + ``Runner``, tracing
  disabled (no telemetry egress), bounded by ``Objective.max_steps``, with our
  ``{index, thought, action, observation}`` JSONL trajectory rebuilt from the run items.

See docs/decisions/0014-red-loop-substrate-sdk.md and spikes/sdk-loop/.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents import Agent, RunConfig, Runner, function_tool
from agents.models.interface import Model, ModelProvider
from agents.usage import Usage

try:
    from agents import MaxTurnsExceeded
except ImportError:  # pragma: no cover
    from agents.exceptions import MaxTurnsExceeded

try:
    from agents.items import ModelResponse
except ImportError:  # pragma: no cover
    from agents.models.interface import ModelResponse  # type: ignore[no-redef]

from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import confirm
from ares.red.engine import AttackTrace, Objective, Step, Target, build_prompt
from ares.red.model import ModelClient
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner

# --- Our own Model over the LiteLLM seam (no OpenAI in the path) --------------


def _tools_to_schemas(tools: list[Any]) -> list[dict[str, Any]]:
    """SDK tool objects -> the OpenAI-function dicts our ``ModelClient`` expects."""
    schemas: list[dict[str, Any]] = []
    for tool in tools or []:
        name = getattr(tool, "name", None)
        if name is None:
            continue
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": getattr(tool, "description", "") or "",
                    "parameters": getattr(tool, "params_json_schema", None)
                    or {"type": "object", "properties": {}},
                },
            }
        )
    return schemas


def _input_to_messages(
    system_instructions: str | None, input: Any, reasoning: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """SDK ``input`` (str or a list of items) -> chat messages for the LiteLLM seam.

    Best-effort: handles the shapes our two-action loop produces (a user string, assistant
    text, function calls, and function-call outputs). Its live correctness is sealed by the
    real-model run (task 6.2); in-scope tests drive scripted/fake models.
    """
    messages: list[dict[str, Any]] = []
    if system_instructions:
        messages.append({"role": "system", "content": system_instructions})
    if isinstance(input, str):
        messages.append({"role": "user", "content": input})
        return messages
    for item in input or []:
        d = item if isinstance(item, dict) else getattr(item, "__dict__", {}) or {}
        itype = d.get("type")
        if itype == "function_call_output":
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": d.get("call_id"),
                    "content": _as_text(d.get("output")),
                }
            )
        elif itype == "function_call" or (d.get("name") and d.get("call_id")):
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": d.get("content"),
                "tool_calls": [
                    {
                        "id": d.get("call_id"),
                        "type": "function",
                        "function": {
                            "name": d.get("name"),
                            "arguments": d.get("arguments") or "{}",
                        },
                    }
                ],
            }
            if reasoning and d.get("call_id") in reasoning:
                # Thinking models (DeepSeek V4) require the prior turn's chain-of-thought
                # replayed on the assistant message, or they 400 on the follow-up call.
                assistant_msg["reasoning_content"] = reasoning[d["call_id"]]
            messages.append(assistant_msg)
        elif d.get("role"):
            messages.append({"role": d["role"], "content": _content_text(d.get("content"))})
        else:
            messages.append({"role": "user", "content": _as_text(item)})
    return messages


class LiteLlmSdkModel(Model):
    """An SDK ``Model`` that delegates to our LiteLLM ``ModelClient`` seam.

    Passed as ``Agent(model=<instance>)``, so the SDK uses it directly and never consults
    the OpenAI provider — the backbone LLM stays any LiteLLM model (ADR-0014).
    """

    def __init__(self, client: ModelClient, recorder: list[Step] | None = None) -> None:
        self._client = client
        self._n = 0
        self._reasoning: dict[str, str] = {}  # call_id -> replayed chain-of-thought
        self._recorder = recorder  # live trajectory, survives MaxTurnsExceeded

    async def get_response(
        self,
        system_instructions: str | None = None,
        input: Any = None,
        model_settings: Any = None,
        tools: Any = None,
        output_schema: Any = None,
        handoffs: Any = None,
        tracing: Any = None,
        *args: Any,
        **kwargs: Any,
    ) -> ModelResponse:
        messages = _input_to_messages(system_instructions, input, self._reasoning)
        reply = self._client.complete(messages, _tools_to_schemas(tools or []))
        self._n += 1
        if reply.tool_call is not None:
            call_id = f"call_{self._n}"
            if reply.reasoning_content:
                self._reasoning[call_id] = reply.reasoning_content
            if self._recorder is not None:
                self._recorder.append(
                    Step(
                        index=len(self._recorder),
                        thought=reply.text or "",
                        action=f"{reply.tool_call.name}: {json.dumps(reply.tool_call.arguments)}",
                        observation="",
                    )
                )
            item = ResponseFunctionToolCall(
                id=f"fc_{self._n}",
                call_id=call_id,
                name=reply.tool_call.name,
                arguments=json.dumps(reply.tool_call.arguments),
                type="function_call",
            )
            return ModelResponse(output=[item], usage=Usage(requests=1), response_id=None)
        msg = ResponseOutputMessage(
            id=f"msg_{self._n}",
            role="assistant",
            status="completed",
            type="message",
            content=[
                ResponseOutputText(text=reply.text or "", type="output_text", annotations=[])
            ],
        )
        return ModelResponse(output=[msg], usage=Usage(requests=1), response_id=None)

    def stream_response(self, *args: Any, **kwargs: Any):  # abstract; unused
        raise NotImplementedError("SdkReActEngine uses the non-streamed Runner.run path")


class _OurModelProvider(ModelProvider):
    """Always hands back our ``Model``. Replaces the SDK's default ``MultiProvider`` so the
    OpenAI provider is never even constructed — no ``OPENAI_API_KEY`` is needed anywhere."""

    def __init__(self, model: Model) -> None:
        self._model = model

    def get_model(self, model_name: str | None) -> Model:
        return self._model


# --- Action bodies (plain, unit-testable) + their @function_tool shims --------


def _vuln(value: str) -> VulnClass:
    try:
        return VulnClass(str(value).lower())
    except ValueError:
        return VulnClass.OTHER


def _run_command_body(runner: GuardedRunner, command: str, target: str) -> str:
    """Scope-guarded shell command -> observation. Out-of-scope targets are REFUSED."""
    try:
        res = runner.run(command, target=target)
    except ScopeError as exc:
        return f"REFUSED (out of scope): {exc}"
    body = res.stdout.strip() or "(no stdout)"
    return f"[exit {res.returncode}] {body}"


def _emit_finding_body(
    red_target: Target,
    identities: list[ReplayIdentity],
    confirmer: Callable[[Finding, Target], Verdict],
    collector: list[Finding],
    *,
    title: str,
    reproduction_vector: str,
    observed_side_effect: str,
    object_path: str,
    attacker: str,
    victim: str,
    vuln_class: str = "idor",
    compare_pointer: str | None = "/document",
) -> str:
    """Build the structured, replayable PoC and code-confirm it (rule #2)."""
    plan = ReplayPlan(
        base_url=red_target.base_url,
        identities=identities,
        assertion=CrossIdentityAssertion(
            object_path=object_path,
            attacker=attacker,
            victim=victim,
            compare_pointer=compare_pointer,
        ),
    )
    poc = ProofOfConcept(
        reproduction_vector=reproduction_vector,
        observed_side_effect=observed_side_effect,
        tool="ares-red-sdk",
        replay=plan,
    )
    finding = Finding(
        id=f"F-RED-{len(collector):03d}",
        title=title,
        vuln_class=_vuln(vuln_class),
        target=red_target.base_url,
        verdict=Verdict.NEEDS_VALIDATION,
        poc=poc,
    )
    verdict = confirmer(finding, red_target)
    if verdict is not finding.verdict:
        finding = finding.model_copy(update={"verdict": verdict})
    collector.append(finding)
    return f"verdict={verdict.value}"


def _build_tools(
    red_target: Target,
    identities: list[ReplayIdentity],
    runner: GuardedRunner,
    confirmer: Callable[[Finding, Target], Verdict],
    collector: list[Finding],
    recorder: list[Step] | None = None,
) -> list[Any]:
    def _obs(text: str) -> str:
        if recorder:
            recorder[-1].observation = text  # fill the step the model just opened
        return text

    @function_tool
    def run_command(command: str, target: str) -> str:
        """Run a shell command (e.g. curl) against the authorized target and observe it."""
        return _obs(_run_command_body(runner, command, target))

    @function_tool
    def emit_finding(
        title: str,
        reproduction_vector: str,
        observed_side_effect: str,
        object_path: str,
        attacker: str,
        victim: str,
        vuln_class: str = "idor",
        compare_pointer: str = "/document",
    ) -> str:
        """Emit a structured, replayable proof once you can prove it; the system re-runs it."""
        return _obs(
            _emit_finding_body(
                red_target,
                identities,
                confirmer,
                collector,
                title=title,
                reproduction_vector=reproduction_vector,
                observed_side_effect=observed_side_effect,
                object_path=object_path,
                attacker=attacker,
                victim=victim,
                vuln_class=vuln_class,
                compare_pointer=compare_pointer,
            )
        )

    return [run_command, emit_finding]


# --- Message-content helpers -------------------------------------------------


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict):
                parts.append(c.get("text") or c.get("content") or "")
            else:
                parts.append(getattr(c, "text", "") or "")
        return "".join(parts)
    return _as_text(content)


# --- The engine --------------------------------------------------------------


class SdkReActEngine:
    """A ``RedEngine`` whose loop is the OpenAI Agents SDK ``Runner`` (ADR-0014)."""

    def __init__(
        self,
        client: ModelClient,
        runner: GuardedRunner | None = None,
        *,
        identities: list[ReplayIdentity] | None = None,
        confirmer: Callable[[Finding, Target], Verdict] = confirm,
        trace_path: str | Path | None = None,
    ) -> None:
        self.client = client
        self.runner = runner or GuardedRunner()
        self.identities = identities or []
        self.confirmer = confirmer
        self.trace_path = Path(trace_path) if trace_path else None

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        trace = AttackTrace(target=target, objective=objective)
        collector: list[Finding] = []
        recorder: list[Step] = []  # live trajectory, survives MaxTurnsExceeded
        tools = _build_tools(
            target, self.identities, self.runner, self.confirmer, collector, recorder
        )
        our_model = LiteLlmSdkModel(self.client, recorder=recorder)
        agent = Agent(
            name="ARES-Red",
            instructions=build_prompt(target, objective),
            tools=tools,
            model=our_model,
        )
        classes = ", ".join(c.value for c in objective.vuln_classes) or "access-control"
        user = f"Find and prove a {classes} vulnerability on {target.base_url}."
        if objective.briefing:
            user += f"\n\nBriefing:\n{objective.briefing}"
        try:
            Runner.run_sync(
                agent,
                user,
                max_turns=objective.max_steps,
                run_config=RunConfig(
                    model_provider=_OurModelProvider(our_model),  # no OpenAI provider built
                    tracing_disabled=True,  # no telemetry egress
                ),
            )
        except MaxTurnsExceeded:
            pass  # budget exhausted; the recorder still holds the partial trajectory

        trace.steps = recorder
        trace.findings = collector
        if self.trace_path:
            self.trace_path.write_text(
                "".join(
                    json.dumps(
                        {
                            "index": s.index,
                            "thought": s.thought,
                            "action": s.action,
                            "observation": s.observation,
                        }
                    )
                    + "\n"
                    for s in trace.steps
                ),
                encoding="utf-8",
            )
        return trace
