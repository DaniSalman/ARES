"""The shared Blue tool-calling loop (explore-blue-architectures tasks 1.2, 3.2a).

Spec "Shared loop with budget and usage": every ARES arm runs each of its agent
roles on one :class:`BlueLoop`. A run has a single :class:`BudgetMeter`; every
loop of the run (roles, phases, samples) charges it, so the case budget is a
total. Sub-budgets (:meth:`BudgetMeter.carve`) enforce their own cap and charge
their parent.

The loop core (:class:`LoopCore`) is framework-agnostic: it talks to an
:class:`LLMBackend` (a scripted :class:`FakeLLM` in tests) and to
:class:`BlueTool` objects, and it reports every LLM call and tool call to a
:class:`LoopTracer`. :class:`BlueLoop` drives it as a LangGraph ``StateGraph``
(:mod:`ares.blue.graph`, ADR 0004).

Behaviour (each point is tested in ``tests/blue/test_loop.py``):

- only the tools in ``allowed_tools | exit_tools`` are offered and executable; a
  call to any other tool returns an error to the model and still counts as a
  tool call;
- a reply without a tool call gets one nudge message; after
  :data:`MAX_NO_TOOL_REPLIES` consecutive such replies the loop stops
  (``no_tool``);
- a tool exception becomes an error tool result, never a crash;
- a tool result is capped at :data:`MAX_RESULT_BYTES` with a truncation marker;
- tool calls and retest calls are checked before they run (a call that would
  exceed the cap is not executed); tokens and wall time are checked before every
  model call, so the run stops once either is spent. Tokens are known only after
  a reply, so the last reply can overshoot the token cap; the overshoot is
  recorded, never hidden.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypedDict

from pydantic import BaseModel, ValidationError

from ares.blue.graph import drive
from ares.eval.blue.protocol import Budget, Usage
from ares.eval.blue.trace import ToolKind

MAX_RESULT_BYTES = 16 * 1024
MAX_NO_TOOL_REPLIES = 3
SUBMIT = "submit"
NUDGE = (
    "Your last reply called no tool. Work only through the tools offered to you, "
    "and end the run by calling the exit tool."
)

Message = dict[str, Any]
StopReason = Literal["submit", "phase_exit", "budget", "no_tool"]


# --------------------------------------------------------------------------- #
# Model backend
# --------------------------------------------------------------------------- #


class ToolCall(TypedDict):
    id: str
    name: str
    args: dict[str, Any]


def tool_call(name: str, args: Mapping[str, Any] | None = None, id: str = "") -> ToolCall:
    """Build a :class:`ToolCall` (an empty ``id`` is filled in by the loop)."""
    return ToolCall(id=id, name=name, args=dict(args or {}))


@dataclass(frozen=True)
class LLMReply:
    """One model reply: text, tool calls and token usage."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    cost_usd: float = 0.0


class LLMBackend(Protocol):
    """A chat model with tool calling. ``tool_schemas`` are OpenAI function schemas."""

    model_name: str

    def complete(
        self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]]
    ) -> LLMReply: ...


class FakeLLMExhausted(RuntimeError):
    """The scripted fake LLM was asked for more replies than its script holds."""


ScriptStep = LLMReply | Callable[[Sequence[Message], Sequence[Mapping[str, Any]]], LLMReply]


class FakeLLM:
    """Replays scripted replies in order (task 1.2). Never calls a model.

    A script step is an :class:`LLMReply` or a callable that builds one from the
    messages and tool schemas it is shown. Every call is recorded in ``calls``.
    """

    def __init__(self, script: Iterable[ScriptStep], model_name: str = "fake/scripted") -> None:
        self.model_name = model_name
        self._script = list(script)
        self.calls: list[tuple[list[Message], list[dict[str, Any]]]] = []

    @property
    def remaining(self) -> int:
        return len(self._script)

    def complete(
        self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]]
    ) -> LLMReply:
        self.calls.append((copy.deepcopy(list(messages)), [dict(s) for s in tool_schemas]))
        if not self._script:
            raise FakeLLMExhausted(
                f"FakeLLM script exhausted after {len(self.calls) - 1} replies"
            )
        step = self._script.pop(0)
        return step(messages, tool_schemas) if callable(step) else step


# --------------------------------------------------------------------------- #
# Budget
# --------------------------------------------------------------------------- #


class BudgetExhausted(RuntimeError):
    """A budget dimension is spent; the action was not run."""


@dataclass(frozen=True)
class Remaining:
    tokens: int
    tool_calls: int
    wall_s: float
    retest_calls: int


class BudgetMeter:
    """One run's budget (spec "Shared loop with budget and usage").

    ``charge`` records usage here and in every ancestor, so the root meter holds
    the run's total. ``remaining`` is the minimum over this meter and its
    ancestors, so a sub-meter can never spend more than its parent has left.
    Wall time is charged explicitly (the loop measures each step with
    :attr:`clock`), so summed usage is deterministic under a fake clock.
    """

    def __init__(
        self,
        budget: Budget,
        *,
        parent: BudgetMeter | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.budget = budget
        self.parent = parent
        self.clock: Callable[[], float] = clock or (parent.clock if parent else time.monotonic)
        self._usage = Usage()

    @property
    def usage(self) -> Usage:
        return self._usage

    def charge(self, usage: Usage) -> None:
        """Record ``usage`` on this meter and every ancestor (never refused)."""
        meter: BudgetMeter | None = self
        while meter is not None:
            meter._usage = meter._usage + usage
            meter = meter.parent

    def _own_remaining(self) -> Remaining:
        u, b = self._usage, self.budget
        return Remaining(
            tokens=max(0, b.max_tokens - u.tokens_in - u.tokens_out),
            tool_calls=max(0, b.max_tool_calls - u.tool_calls),
            wall_s=max(0.0, b.max_wall_s - u.wall_s),
            retest_calls=max(0, b.max_retest_calls - u.retest_calls),
        )

    def remaining(self) -> Remaining:
        """What is left: the minimum over this meter and its ancestors."""
        rem = self._own_remaining()
        meter = self.parent
        while meter is not None:
            up = meter._own_remaining()
            rem = Remaining(
                tokens=min(rem.tokens, up.tokens),
                tool_calls=min(rem.tool_calls, up.tool_calls),
                wall_s=min(rem.wall_s, up.wall_s),
                retest_calls=min(rem.retest_calls, up.retest_calls),
            )
            meter = meter.parent
        return rem

    def exhaustion(self) -> str | None:
        """Why the run must stop (tokens, tool calls or wall time spent), else None."""
        rem = self.remaining()
        if rem.tool_calls <= 0:
            return "tool-call budget exhausted"
        if rem.tokens <= 0:
            return "token budget exhausted"
        if rem.wall_s <= 0:
            return "wall-time budget exhausted"
        return None

    @property
    def exhausted(self) -> bool:
        return self.exhaustion() is not None

    def check(self) -> None:
        """Raise :class:`BudgetExhausted` if the run must stop."""
        reason = self.exhaustion()
        if reason:
            raise BudgetExhausted(reason)

    def require(self, *, tool_calls: int = 0, retest_calls: int = 0) -> None:
        """Raise :class:`BudgetExhausted` unless the next action fits (nothing is charged)."""
        rem = self.remaining()
        if tool_calls and rem.tool_calls < tool_calls:
            raise BudgetExhausted("tool-call budget exhausted")
        if retest_calls and rem.retest_calls < retest_calls:
            raise BudgetExhausted("retest budget exhausted")

    def carve(self, fraction: float) -> BudgetMeter:
        """A sub-meter capped at ``fraction`` of what is left now; it charges this meter.

        Caps are rounded down, so sub-meters carved from one meter never sum to
        more than it had left (spec "Samples share one budget").
        """
        if not 0 < fraction <= 1:
            raise ValueError(f"fraction must be in (0, 1], got {fraction}")
        rem = self.remaining()
        tokens, calls = int(rem.tokens * fraction), int(rem.tool_calls * fraction)
        wall = rem.wall_s * fraction
        if tokens <= 0 or calls <= 0 or wall <= 0:
            raise BudgetExhausted(f"nothing left to carve ({rem})")
        sub = Budget(max_tokens=tokens, max_tool_calls=calls, max_wall_s=wall,
                     max_retest_calls=int(rem.retest_calls * fraction))
        return BudgetMeter(sub, parent=self)


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #


class ToolError(Exception):
    """A tool refused or could not run; the message is returned to the model.

    ``attributes`` are recorded on the tool's trace span (e.g. ``ares.strip_failed``).
    """

    def __init__(self, message: str, *,
                 attributes: Mapping[str, str | int | float | bool] | None = None) -> None:
        super().__init__(message)
        self.attributes = dict(attributes or {})


FileRef = Mapping[str, Any]  # {"path": str, "start": int | None, "end": int | None}


@dataclass(frozen=True)
class ToolOutput:
    """What a tool returns: the text the model sees, plus trace metadata.

    ``data`` carries a structured payload (e.g. a validated submission) to the
    caller; it is never shown to the model. ``path`` names the file a result
    shows, for the spotlight envelope.
    """

    text: str
    files_read: tuple[FileRef, ...] = ()
    files_edited: tuple[FileRef, ...] = ()
    bytes_read: int = 0
    attributes: Mapping[str, str | int | float | bool] = field(default_factory=dict)
    data: Any = None
    path: str | None = None


@dataclass(frozen=True)
class BlueTool:
    """A tool offered to the model: name, trace kind, schema and implementation."""

    name: str
    kind: ToolKind
    description: str
    args_model: type[BaseModel]
    fn: Callable[[Any], ToolOutput | str]

    def schema(self) -> dict[str, Any]:
        """The OpenAI function schema the model is shown."""
        return {"type": "function", "function": {
            "name": self.name,
            "description": self.description,
            "parameters": self.args_model.model_json_schema(),
        }}

    def parse(self, args: Mapping[str, Any]) -> BaseModel:
        """Validate the model's arguments (raises pydantic ``ValidationError``)."""
        return self.args_model.model_validate(dict(args))

    def invoke(self, parsed: BaseModel) -> ToolOutput:
        out = self.fn(parsed)
        return ToolOutput(text=out) if isinstance(out, str) else out


def cap_text(text: str, limit: int = MAX_RESULT_BYTES) -> str:
    """Cap ``text`` at ``limit`` UTF-8 bytes, marker included."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    marker = f"\n[truncated: {len(raw)} bytes total, showing the first {{n}}]"
    keep = limit - len(marker.format(n=limit).encode("utf-8"))
    head = raw[:keep].decode("utf-8", errors="ignore")
    return head + marker.format(n=len(head.encode("utf-8")))


# --------------------------------------------------------------------------- #
# Tracing interface (implemented over OpenTelemetry in ares.blue.tracing)
# --------------------------------------------------------------------------- #


class LLMSpan(Protocol):
    def finish(self, reply: LLMReply) -> None: ...


class ToolSpan(Protocol):
    def finish(
        self, args: Mapping[str, Any], output: ToolOutput | None, error: str | None
    ) -> None: ...


class LoopTracer(Protocol):
    """Receives one span per LLM call and per tool call, in order.

    ``step`` is the index of the most recently started span (-1 before any), so
    a tool can record the step it runs in (spec "Raw reads are visible").
    """

    step: int

    def llm_call(self, *, agent: str, model: str) -> AbstractContextManager[LLMSpan]: ...

    def tool_call(
        self, *, agent: str, tool: str, kind: str
    ) -> AbstractContextManager[ToolSpan]: ...


class _NullSpan:
    def finish(self, *_args: Any) -> None:
        pass


class NullTracer:
    """A tracer that only counts steps (for runs without trace export)."""

    def __init__(self) -> None:
        self.step = -1

    @contextmanager
    def llm_call(self, *, agent: str, model: str) -> Any:
        self.step += 1
        yield _NullSpan()

    @contextmanager
    def tool_call(self, *, agent: str, tool: str, kind: str) -> Any:
        self.step += 1
        yield _NullSpan()


# --------------------------------------------------------------------------- #
# The loop
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class LoopOutcome:
    """How a :meth:`BlueLoop.run` ended.

    ``messages`` is the conversation without the system prompt, so a caller can
    continue it (e.g. the next phase of a phased arm). ``exit_data`` is the exit
    tool's structured payload (e.g. the validated submission).
    """

    stopped_by: StopReason
    exit_args: dict[str, Any] | None
    messages: list[Message]
    exit_tool: str | None = None
    exit_data: Any = None
    reason: str = ""


class LoopState(TypedDict, total=False):
    """The loop state passed between the model and tools steps."""

    messages: list[Message]
    pending: list[ToolCall]
    no_tool_streak: int
    stopped_by: StopReason | None
    exit_tool: str | None
    exit_args: dict[str, Any] | None
    exit_data: Any
    reason: str


ResultRenderer = Callable[[BlueTool, ToolOutput], str]


class LoopCore:
    """The model and tools steps of one :meth:`BlueLoop.run` (framework-agnostic).

    Each step takes the state and returns a partial update; the LangGraph
    adapter (:func:`ares.blue.graph.drive`) runs them as graph nodes until
    ``stopped_by`` is set.
    """

    def __init__(
        self,
        loop: BlueLoop,
        system: str,
        offered: Mapping[str, BlueTool],
        exit_tools: frozenset[str],
    ) -> None:
        self.loop = loop
        self.system = system
        self.offered = offered
        self.exit_tools = exit_tools
        self.schemas = [t.schema() for t in offered.values()]
        self._ids = 0

    def _next_id(self) -> str:
        self._ids += 1
        return f"call_{self._ids}"

    def model_step(self, state: LoopState) -> LoopState:
        loop, meter = self.loop, self.loop.meter
        reason = meter.exhaustion()
        if reason:
            return {"stopped_by": "budget", "reason": reason}
        messages = list(state["messages"])
        start = meter.clock()
        with loop.tracer.llm_call(agent=loop.agent, model=loop.llm.model_name) as span:
            reply = loop.llm.complete(
                [{"role": "system", "content": self.system}, *messages], self.schemas)
            span.finish(reply)
        meter.charge(Usage(tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
                           tokens_cached=reply.tokens_cached, llm_calls=1,
                           wall_s=meter.clock() - start))
        seen: set[str] = set()
        calls: list[ToolCall] = []
        for tc in reply.tool_calls:
            call_id = tc.get("id") or ""
            if not call_id or call_id in seen:
                call_id = self._next_id()
            seen.add(call_id)
            calls.append(ToolCall(id=call_id, name=tc["name"], args=dict(tc.get("args") or {})))
        messages.append({"role": "assistant", "content": reply.text,
                         "tool_calls": [dict(c) for c in calls]})
        if calls:
            return {"messages": messages, "pending": calls, "no_tool_streak": 0}
        streak = state.get("no_tool_streak", 0) + 1
        if streak >= MAX_NO_TOOL_REPLIES:
            return {"messages": messages, "pending": [], "no_tool_streak": streak,
                    "stopped_by": "no_tool",
                    "reason": f"{streak} consecutive replies without a tool call"}
        messages.append({"role": "user", "content": NUDGE})
        return {"messages": messages, "pending": [], "no_tool_streak": streak}

    def tools_step(self, state: LoopState) -> LoopState:
        meter = self.loop.meter
        messages = list(state["messages"])
        update: LoopState = {"pending": []}
        stopped: StopReason | None = None
        for call in state.get("pending", []):
            if stopped is not None:
                messages.append(_tool_message(call, "not executed: the run has ended"))
                continue
            try:
                meter.require(tool_calls=1)
            except BudgetExhausted as exc:
                stopped = "budget"
                update["reason"] = str(exc)
                messages.append(_tool_message(call, f"not executed: {exc}"))
                continue
            meter.charge(Usage(tool_calls=1))
            start = meter.clock()
            text, ok, out, args = self._execute(call)
            meter.charge(Usage(wall_s=meter.clock() - start))
            messages.append(_tool_message(call, text))
            if ok and call["name"] in self.exit_tools:
                stopped = "submit" if call["name"] == SUBMIT else "phase_exit"
                update["exit_tool"] = call["name"]
                update["exit_args"] = args
                update["exit_data"] = out.data if out else None
        update["messages"] = messages
        if stopped is not None:
            update["stopped_by"] = stopped
        return update

    def _execute(self, call: ToolCall) -> tuple[str, bool, ToolOutput | None, dict[str, Any]]:
        """Run one tool call; every failure becomes an error result."""
        loop = self.loop
        name, args = call["name"], dict(call["args"])
        tool = self.offered.get(name)
        kind = tool.kind if tool else "other"
        with loop.tracer.tool_call(agent=loop.agent, tool=name, kind=kind) as span:
            if tool is None:
                err = (f"error: tool {name!r} is not available here; "
                       f"available tools: {sorted(self.offered)}")
                span.finish(args, None, err)
                return err, False, None, args
            try:
                parsed = tool.parse(args)
                args = parsed.model_dump(mode="json")
                out = tool.invoke(parsed)
            except ValidationError as exc:
                err = f"error: invalid arguments for {name}: {_validation_summary(exc)}"
                span.finish(args, None, err)
                return err, False, None, args
            except ToolError as exc:
                err = f"error: {exc}"
                meta = ToolOutput(text="", attributes=exc.attributes) if exc.attributes else None
                span.finish(args, meta, err)
                return err, False, None, args
            except Exception as exc:  # noqa: BLE001 - a tool crash is reported, never raised
                err = f"error: {name} failed: {type(exc).__name__}: {exc}"
                span.finish(args, None, err)
                return err, False, None, args
            span.finish(args, out, None)
        capped = ToolOutput(**{**out.__dict__, "text": cap_text(out.text)})
        text = loop.render_result(tool, capped) if loop.render_result else capped.text
        return text, True, out, args


def _tool_message(call: ToolCall, text: str) -> Message:
    return {"role": "tool", "tool_call_id": call["id"], "name": call["name"], "content": text}


def _validation_summary(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or '<args>'}: {e['msg']}" for e in exc.errors()
    )


class BlueLoop:
    """One agent conversation over the shared tools, budget and tracer.

    ``render_result`` (optional) turns a successful tool output into the text the
    model sees; the ``spotlight`` comment policy uses it for its envelope
    (:func:`ares.blue.prompts.result_renderer`).
    """

    def __init__(
        self,
        llm: LLMBackend,
        tools: Mapping[str, BlueTool] | Iterable[BlueTool],
        meter: BudgetMeter,
        tracer: LoopTracer | None = None,
        agent: str = "main",
        *,
        render_result: ResultRenderer | None = None,
    ) -> None:
        self.llm = llm
        self.tools = dict(tools) if isinstance(tools, Mapping) else {t.name: t for t in tools}
        self.meter = meter
        self.tracer: LoopTracer = tracer if tracer is not None else NullTracer()
        self.agent = agent
        self.render_result = render_result

    def run(
        self,
        system: str,
        messages: Sequence[Message],
        allowed_tools: Iterable[str],
        exit_tools: Iterable[str] = (SUBMIT,),
    ) -> LoopOutcome:
        """Run until an exit tool succeeds, the budget is spent, or the model stops."""
        exits = frozenset(exit_tools)
        names = frozenset(allowed_tools) | exits
        unknown = sorted(names - set(self.tools))
        if unknown:
            raise ValueError(f"unknown tools for this loop: {unknown}")
        if not exits:
            raise ValueError("a loop needs at least one exit tool")
        offered = {n: self.tools[n] for n in sorted(names)}
        core = LoopCore(self, system, offered, exits)
        state = drive(core, {"messages": [dict(m) for m in messages], "pending": [],
                             "no_tool_streak": 0, "stopped_by": None})
        return LoopOutcome(
            stopped_by=state["stopped_by"] or "budget",
            exit_args=state.get("exit_args"),
            messages=state["messages"],
            exit_tool=state.get("exit_tool"),
            exit_data=state.get("exit_data"),
            reason=state.get("reason", ""),
        )
