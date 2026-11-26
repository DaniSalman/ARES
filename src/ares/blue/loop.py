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
  exceed the cap is not executed); wall time is checked before every model call;
- before every model call the prompt's input tokens are estimated offline
  (:func:`estimate_input_tokens`: UTF-8 bytes / 2 plus fixed allowances, no
  tokenizer download). If the estimate does not fit the tokens left, the run
  stops (``budget``) without calling the model; otherwise the backend is asked
  for at most ``remaining - estimate`` output tokens, clamped to the model's own
  output maximum (:func:`output_limit`: the backend's ``max_output_tokens``,
  :data:`DEFAULT_MAX_OUTPUT_TOKENS` for a backend that does not say, and in every
  case litellm's offline map for the model name when it knows the model), and
  the run stops (``budget``) when that cap is below
  :data:`MIN_OUTPUT_TOKENS`. The estimate is conservative but not exact, so any
  residual overshoot is recorded on the meter (:attr:`BudgetMeter.token_overshoot`),
  never hidden.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ares.blue.errors import ErrorKind, is_timeout
from ares.blue.errors import classify as classify_model_error
from ares.blue.graph import drive
from ares.eval.blue.protocol import Budget, Usage
from ares.eval.blue.trace import ToolKind

MAX_RESULT_BYTES = 16 * 1024
MAX_NO_TOOL_REPLIES = 3
SUBMIT = "submit"
def nudge(exit_tools: Iterable[str]) -> str:
    """The message after a reply without a tool call; it names the exit tool(s)."""
    exits = sorted(exit_tools)
    if exits == [SUBMIT]:
        how = ("end the run by calling submit with your final JSON object as its "
               "arguments; a JSON object written as a plain reply does not end the run")
    else:
        how = f"end this step by calling {' or '.join(exits)}"
    return f"Your last reply called no tool. Work only through the tools offered to you, {how}."


NUDGE = nudge([SUBMIT])

Message = dict[str, Any]
StopReason = Literal["submit", "phase_exit", "budget", "no_tool", "error"]


# --------------------------------------------------------------------------- #
# Model backend
# --------------------------------------------------------------------------- #


class ToolCall(TypedDict):
    id: str
    name: str
    args: dict[str, Any]
    # set when the provider could not parse the call's arguments (QA-n): the loop
    # answers it with an error naming the problem instead of running the tool
    error: NotRequired[str]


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
    # What the provider says answered (litellm ``response.model``; "" if not stated):
    # an alias such as ``deepseek-chat`` can be remapped server-side.
    response_model: str = ""
    system_fingerprint: str = ""


def response_identity(response: Any) -> tuple[str, str]:
    """``(model, system_fingerprint)`` a provider response reports ("" when absent).

    Works on a litellm ``ModelResponse`` (attributes) and on a plain mapping.
    """
    def field(name: str) -> str:
        value = response.get(name) if isinstance(response, Mapping) else getattr(
            response, name, None)
        return value.strip() if isinstance(value, str) else ""

    return field("model"), field("system_fingerprint")


class LLMBackend(Protocol):
    """A chat model with tool calling. ``tool_schemas`` are OpenAI function schemas.

    ``max_tokens`` caps the reply's output tokens (the loop passes what the token
    budget has left after the prompt, clamped to ``max_output_tokens``); ``timeout``
    caps the call in seconds (the loop passes the wall time left).
    ``max_output_tokens`` (optional attribute) is the model's own output maximum: a
    provider rejects a larger ``max_tokens`` (e.g. HTTP 400 above DeepSeek's 8192).
    """

    model_name: str

    def complete(
        self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]],
        *, max_tokens: int | None = None, timeout: float | None = None,
    ) -> LLMReply: ...


DEFAULT_MAX_OUTPUT_TOKENS = 4096  # for a backend that does not state its output maximum
# Per-call timeout cap: a call that hits it with wall time to spare is a provider
# hang (infra, retried); a call bounded by the wall time left is a budget stop.
MODEL_CALL_TIMEOUT_S = 300.0
MIN_OUTPUT_TOKENS = 256  # a reply cap below this cannot hold a useful tool call: stop


def output_limit(llm: object) -> int | None:
    """The output maximum a call to ``llm`` may ask for (None: unbounded).

    The smaller of the backend's stated ``max_output_tokens`` (missing:
    :data:`DEFAULT_MAX_OUTPUT_TOKENS`; ``None``: no statement) and litellm's
    offline map for its ``model_name`` (QA2-1: a backend that states nothing, or
    too much, still never asks a known model for more than it accepts). An
    unknown model name (e.g. a scripted fake's) adds no limit.
    """
    stated = getattr(llm, "max_output_tokens", DEFAULT_MAX_OUTPUT_TOKENS)
    mapped = _mapped_max_output(str(getattr(llm, "model_name", "") or ""))
    limits = [v for v in (stated, mapped) if v is not None]
    return min(limits) if limits else None


def _mapped_max_output(model: str) -> int | None:
    if not model:
        return None
    try:
        from ares.blue.llm_litellm import mapped_max_output
    except ImportError:  # litellm not installed: nothing to look up
        return None
    return mapped_max_output(model)


# QA2-2: a conservative, offline token estimate. Byte-level BPE tokenizers emit
# about one token per 1-1.5 UTF-8 bytes for CJK, Arabic or base64 and ~4 bytes
# per token for English and code, so bytes / 2 stays above the real count for
# everything but pathological input (e.g. long runs of emoji or random bytes),
# where the meter's token_overshoot still records the excess.
BYTES_PER_TOKEN = 2
MESSAGE_OVERHEAD_TOKENS = 8  # role markers and separators per message


def _json_bytes(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))


def estimate_input_tokens(
    messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]]
) -> int:
    """An offline, deliberately high estimate of a prompt's input tokens.

    ``ceil(bytes / 2)`` of each serialized message plus
    :data:`MESSAGE_OVERHEAD_TOKENS` per message, plus ``ceil(bytes / 2)`` of each
    serialized tool schema. No tokenizer is downloaded and nothing is sent anywhere.
    """
    msgs = sum(math.ceil(_json_bytes(m) / BYTES_PER_TOKEN) + MESSAGE_OVERHEAD_TOKENS
               for m in messages)
    return msgs + sum(math.ceil(_json_bytes(s) / BYTES_PER_TOKEN) for s in tool_schemas)


def _prefix_bytes(messages: Sequence[Message], n: int) -> int:
    return sum(_json_bytes(m) for m in messages[:n])


# (message count, serialized bytes of that prefix, provider-reported prompt tokens)
PromptAnchor = tuple[int, int, int]


def prompt_anchor(prompt: Sequence[Message], tokens_in: int) -> PromptAnchor:
    """The anchor a call leaves for the next estimate (see :func:`next_call_estimate`)."""
    return (len(prompt), _prefix_bytes(prompt, len(prompt)), tokens_in)


def next_call_estimate(prompt: Sequence[Message], schemas: Sequence[Mapping[str, Any]],
                       anchor: PromptAnchor | None) -> int:
    """Input tokens of the NEXT call only (QA3-3), shared by every loop (ARES arms and
    the baseline harness): the offline estimate of the whole prompt or, when the
    anchored call's prompt is an unchanged prefix, its reported size plus the offline
    estimate of the messages added since, whichever is lower."""
    full = estimate_input_tokens(prompt, schemas)
    if anchor is None:
        return full
    n, size, real = anchor
    if len(prompt) < n or _prefix_bytes(prompt, n) != size:
        return full
    return min(full, real + estimate_input_tokens(prompt[n:], []))


class FakeLLMExhausted(RuntimeError):
    """The scripted fake LLM was asked for more replies than its script holds."""


ScriptStep = LLMReply | Callable[[Sequence[Message], Sequence[Mapping[str, Any]]], LLMReply]


class FakeLLM:
    """Replays scripted replies in order (task 1.2). Never calls a model.

    A script step is an :class:`LLMReply` or a callable that builds one from the
    messages and tool schemas it is shown. Every call is recorded in ``calls``.
    Like a real provider, it honours ``max_tokens``: a scripted reply's
    ``tokens_out`` is clipped to it (``honour_max_tokens=False`` models a backend
    that ignores the cap).
    """

    def __init__(self, script: Iterable[ScriptStep], model_name: str = "fake/scripted",
                 *, honour_max_tokens: bool = True,
                 max_output_tokens: int | None = None) -> None:
        self.model_name = model_name
        self.honour_max_tokens = honour_max_tokens
        self.max_output_tokens = max_output_tokens  # None: no model output maximum
        self._script = list(script)
        self.calls: list[tuple[list[Message], list[dict[str, Any]]]] = []
        self.max_tokens: list[int | None] = []  # the output cap of each call
        self.timeouts: list[float | None] = []  # the timeout of each call

    @property
    def remaining(self) -> int:
        return len(self._script)

    def complete(
        self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]],
        *, max_tokens: int | None = None, timeout: float | None = None,
    ) -> LLMReply:
        self.calls.append((copy.deepcopy(list(messages)), [dict(s) for s in tool_schemas]))
        self.max_tokens.append(max_tokens)
        self.timeouts.append(timeout)
        if not self._script:
            raise FakeLLMExhausted(
                f"FakeLLM script exhausted after {len(self.calls) - 1} replies"
            )
        step = self._script.pop(0)
        reply = step(messages, tool_schemas) if callable(step) else step
        if self.honour_max_tokens and max_tokens is not None and reply.tokens_out > max_tokens:
            reply = dataclasses.replace(reply, tokens_out=max_tokens)
        return reply


# --------------------------------------------------------------------------- #
# Budget
# --------------------------------------------------------------------------- #


class BudgetExhausted(RuntimeError):
    """A budget dimension is spent; the action was not run."""


_NO_ZERO_RETESTS = ("a sub-meter with 0 retests while the parent has {} would silently "
                    "lose retest; give it at least 1 (or use a parent with no retests when "
                    "the retest tool is off)")


class Allowance(BaseModel):
    """A Budget-shaped cap whose dimensions may be zero (e.g. a ranker with no model calls)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_tokens: int = Field(ge=0)
    max_tool_calls: int = Field(ge=0)
    max_wall_s: float = Field(ge=0)
    max_retest_calls: int = Field(default=0, ge=0)

    @classmethod
    def of(cls, budget: Budget | Allowance) -> Allowance:
        return budget if isinstance(budget, Allowance) else cls(
            max_tokens=budget.max_tokens, max_tool_calls=budget.max_tool_calls,
            max_wall_s=budget.max_wall_s, max_retest_calls=budget.max_retest_calls)

    def __add__(self, other: Allowance) -> Allowance:
        return Allowance(max_tokens=self.max_tokens + other.max_tokens,
                         max_tool_calls=self.max_tool_calls + other.max_tool_calls,
                         max_wall_s=self.max_wall_s + other.max_wall_s,
                         max_retest_calls=self.max_retest_calls + other.max_retest_calls)

    def fits(self, cap: Allowance) -> bool:
        """True if every dimension is at most ``cap``'s."""
        return (self.max_tokens <= cap.max_tokens and self.max_tool_calls <= cap.max_tool_calls
                and self.max_wall_s <= cap.max_wall_s
                and self.max_retest_calls <= cap.max_retest_calls)


ZERO = Allowance(max_tokens=0, max_tool_calls=0, max_wall_s=0.0)


@dataclass(frozen=True)
class Remaining:
    tokens: int
    tool_calls: int
    wall_s: float
    retest_calls: int

    def as_allowance(self) -> Allowance:
        return Allowance(max_tokens=self.tokens, max_tool_calls=self.tool_calls,
                         max_wall_s=self.wall_s, max_retest_calls=self.retest_calls)


class BudgetMeter:
    """One run's budget (spec "Shared loop with budget and usage").

    ``charge`` records usage here and in every ancestor, so the root meter holds
    the run's total. ``remaining`` is the minimum over this meter and its
    ancestors, so a sub-meter can never spend more than its parent has left.
    Sub-meters come from :meth:`carve` or :meth:`split`; the caps handed out
    never sum to more than the parent's own cap. Wall time is charged explicitly
    (the loop measures each step with :attr:`clock`), so summed usage is
    deterministic under a fake clock.
    """

    def __init__(
        self,
        budget: Budget | Allowance,
        *,
        parent: BudgetMeter | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.budget = Allowance.of(budget)
        self.parent = parent
        self.clock: Callable[[], float] = clock or (parent.clock if parent else time.monotonic)
        self._usage = Usage()
        self._direct = Usage()  # charged on this meter itself, not through a sub-meter
        self._allocated = ZERO  # caps handed to sub-meters
        self.token_overshoot = 0  # tokens charged beyond the cap (recorded, never hidden)

    @property
    def usage(self) -> Usage:
        return self._usage

    def charge(self, usage: Usage) -> None:
        """Record ``usage`` on this meter and every ancestor (never refused)."""
        self._direct = self._direct + usage
        meter: BudgetMeter | None = self
        while meter is not None:
            before = meter._own_remaining().tokens
            meter._usage = meter._usage + usage
            spent = usage.tokens_in + usage.tokens_out
            meter.token_overshoot += max(0, spent - before)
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

    def _unallocated(self) -> Allowance:
        """This meter's cap minus its direct spending and the caps already handed out."""
        b, d, a = self.budget, self._direct, self._allocated
        own = Allowance(
            max_tokens=max(0, b.max_tokens - d.tokens_in - d.tokens_out - a.max_tokens),
            max_tool_calls=max(0, b.max_tool_calls - d.tool_calls - a.max_tool_calls),
            max_wall_s=max(0.0, b.max_wall_s - d.wall_s - a.max_wall_s),
            max_retest_calls=max(0, b.max_retest_calls - d.retest_calls - a.max_retest_calls))
        rem = self.remaining().as_allowance()
        return Allowance(max_tokens=min(own.max_tokens, rem.max_tokens),
                         max_tool_calls=min(own.max_tool_calls, rem.max_tool_calls),
                         max_wall_s=min(own.max_wall_s, rem.max_wall_s),
                         max_retest_calls=min(own.max_retest_calls, rem.max_retest_calls))

    def carve(self, budget: Budget | Allowance) -> BudgetMeter:
        """A sub-meter capped at ``budget``; it charges this meter.

        Refused unless ``budget`` fits in what this meter has not yet spent or
        handed out, so carved caps never sum to more than this meter's cap, and
        refused if it would get 0 retests while this meter still has some (QA-d).
        """
        cap = Allowance.of(budget)
        free = self._unallocated()
        if not cap.fits(free):
            raise BudgetExhausted(f"cannot carve {cap}: only {free} is unallocated")
        if cap.max_retest_calls == 0 and free.max_retest_calls >= 1:
            raise BudgetExhausted(_NO_ZERO_RETESTS.format(free.max_retest_calls))
        self._allocated = self._allocated + cap
        return BudgetMeter(cap, parent=self)

    def split(
        self, reserve: Budget | Allowance, n: int, *, ranker_runs: bool = False
    ) -> tuple[BudgetMeter, list[BudgetMeter]]:
        """Atomically split this meter into a ranker and ``n`` samples (spec "Samples share
        one budget").

        Refused if anything was charged or carved already. ``reserve`` is set aside
        for the ranker; each sample gets exactly ``1/n`` of the remainder in every
        dimension (integers rounded down), and the rounding leftovers go to the
        ranker, so ranker + samples equal this meter's cap exactly. Retests are never
        silently zero (QA-d): if this meter has any, the ranker and every sample
        must get at least one, or the split is refused. (Tokens may be 0 for the
        ranker, but only as the reserve's explicit value: it makes no model call.)
        ``ranker_runs=True`` (the sample arm's ranker builds and tests candidates)
        also refuses a reserve with 0 tool calls or 0 wall time, which would leave
        the ranker only rounding leftovers to run on.
        """
        if n < 1:
            raise ValueError(f"n must be at least 1, got {n}")
        if self._usage != Usage() or self._allocated != ZERO:
            raise ValueError("split must come first: this meter was already charged or carved")
        total = self._unallocated()
        res = Allowance.of(reserve)
        if not res.fits(total):
            raise ValueError(f"ranker reserve {res} does not fit the budget {total}")
        if ranker_runs and (res.max_tool_calls <= 0 or res.max_wall_s <= 0):
            raise ValueError(f"ranker reserve {res} has no tool calls or no wall time, but "
                             "the ranker runs builds and tests")
        tokens = total.max_tokens - res.max_tokens
        calls = total.max_tool_calls - res.max_tool_calls
        wall = total.max_wall_s - res.max_wall_s
        retests = total.max_retest_calls - res.max_retest_calls
        per_wall = wall / n
        while per_wall * n > wall:  # float rounding must never overshoot the remainder
            per_wall = math.nextafter(per_wall, 0.0)
        per = Allowance(max_tokens=tokens // n, max_tool_calls=calls // n, max_wall_s=per_wall,
                        max_retest_calls=retests // n)
        if per.max_tokens <= 0 or per.max_tool_calls <= 0 or per.max_wall_s <= 0:
            raise ValueError(f"budget too small to give {n} samples a share after the "
                             f"reserve: {per}")
        ranker_retests = res.max_retest_calls + retests - n * per.max_retest_calls
        if total.max_retest_calls >= 1 and (per.max_retest_calls == 0 or ranker_retests == 0):
            raise ValueError(f"{total.max_retest_calls} retest(s) cannot give the ranker and "
                             f"each of {n} samples at least one; lower n, raise "
                             "max_retest_calls, or split a meter with no retests when the "
                             "retest tool is off")
        ranker_wall = max(0.0, total.max_wall_s - n * per_wall)
        while ranker_wall > 0 and ranker_wall + n * per_wall > total.max_wall_s:
            ranker_wall = math.nextafter(ranker_wall, 0.0)
        ranker_cap = Allowance(
            max_tokens=res.max_tokens + tokens - n * per.max_tokens,
            max_tool_calls=res.max_tool_calls + calls - n * per.max_tool_calls,
            max_wall_s=ranker_wall,
            max_retest_calls=ranker_retests)
        # The shares are computed to sum to ``total`` exactly, so they are handed out
        # directly (re-checking each through carve would trip on float rounding).
        self._allocated = total
        return BudgetMeter(ranker_cap, parent=self), [
            BudgetMeter(per, parent=self) for _ in range(n)]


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


class MeteredContext(Protocol):
    """What a tool context shares with the loop that runs its tools."""

    meter: BudgetMeter
    tracer: LoopTracer


@dataclass(frozen=True)
class BlueTool:
    """A tool offered to the model: name, trace kind, schema and implementation.

    ``context`` is the :class:`~ares.blue.tools.base.ToolContext` the tool is bound
    to (set by :func:`ares.blue.tools.toolkit`); :class:`BlueLoop` refuses a tool
    whose context charges a different meter or reports to a different tracer.
    """

    name: str
    kind: ToolKind
    description: str
    args_model: type[BaseModel]
    fn: Callable[[Any], ToolOutput | str]
    context: MeteredContext | None = field(default=None, compare=False, repr=False)
    # Exceptions that abort the run instead of becoming an error result (a harness
    # fault the model must not paper over, e.g. a provenance violation).
    fatal: tuple[type[BaseException], ...] = field(default=(), compare=False, repr=False)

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
    def finish(self, reply: LLMReply, error: str | None = None) -> None:
        """``error`` is the failed call's exception type name (never its message)."""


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
    # for stopped_by "error": content / infra / config (ares.blue.errors)
    error_kind: ErrorKind | None = None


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
    error_kind: ErrorKind


# Renders every tool message the model sees: (tool or tool name, output) -> text.
ResultRenderer = Callable[["BlueTool | str", ToolOutput], str]
# Sees every successful tool output (tool name, output), e.g. the sweep arm's hits.
# It may return a replacement output (what the model sees and the span records, e.g.
# the phased arm's Verify revert note) or raise ToolError to refuse the call (it then
# becomes an error result, e.g. a submit verdict a no-change patch does not allow).
ToolOutputHook = Callable[[str, ToolOutput], "ToolOutput | None"]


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
        # QA3-3: the provider's reported prompt size of the last call, and the
        # prompt prefix it covered (message count, serialized bytes)
        self._anchor: PromptAnchor | None = None

    def next_prompt_estimate(self, prompt: Sequence[Message]) -> int:
        """Input tokens of the NEXT call only (QA3-3).

        The offline estimate (:func:`estimate_input_tokens`, deliberately high:
        about 2x real for code) of the whole prompt, or, when the previous call's
        prompt is an unchanged prefix of this one, the provider-reported size of
        that call plus the offline estimate of the messages added since,
        whichever is lower. The rest of the run is never pre-charged.
        """
        return next_call_estimate(prompt, self.schemas, self._anchor)

    def model_step(self, state: LoopState) -> LoopState:
        loop, meter = self.loop, self.loop.meter
        reason = meter.exhaustion()
        if reason:
            return {"stopped_by": "budget", "reason": reason}
        messages = list(state["messages"])
        prompt = [{"role": "system", "content": self.system}, *messages]
        estimate = self.next_prompt_estimate(prompt)
        left = meter.remaining().tokens
        if estimate >= left:  # stop before the call: the prompt alone would not fit
            return {"stopped_by": "budget",
                    "reason": f"token budget exhausted: the next prompt is ~{estimate} "
                              f"tokens and {left} are left"}
        cap = left - estimate
        limit = output_limit(loop.llm)
        if limit is not None:
            cap = min(cap, limit)
        if cap < MIN_OUTPUT_TOKENS:
            return {"stopped_by": "budget",
                    "reason": f"token budget exhausted: only {cap} tokens are left for the "
                              f"reply (minimum {MIN_OUTPUT_TOKENS})"}
        start = meter.clock()
        wall_left = meter.remaining().wall_s
        call_timeout = min(wall_left, MODEL_CALL_TIMEOUT_S)
        with loop.tracer.llm_call(agent=loop.agent, model=loop.llm.model_name) as span:
            try:
                reply = loop.llm.complete(prompt, self.schemas, max_tokens=cap,
                                          timeout=call_timeout)
            except FakeLLMExhausted:
                raise  # a test-script bug, never a run outcome
            except Exception as exc:  # noqa: BLE001 - a failed model call ends the run
                err = classify_model_error(exc)
                span.finish(LLMReply(), err.type_name)
                meter.charge(Usage(llm_calls=1, wall_s=meter.clock() - start))
                # V2/QA3-7: the wall budget, not the provider, ended this call
                if meter.remaining().wall_s <= 0 or (
                        is_timeout(exc) and call_timeout >= wall_left):
                    return {"stopped_by": "budget",
                            "reason": f"wall-clock budget exhausted during a model call "
                                      f"({err.label})"}
                # only type and status: provider messages can echo the prompt or credentials
                return {"stopped_by": "error", "reason": f"model call failed: {err.label}",
                        "error_kind": err.kind}
            span.finish(reply)
        if reply.tokens_in > 0:
            self._anchor = prompt_anchor(prompt, reply.tokens_in)
        meter.charge(Usage(tokens_in=reply.tokens_in, tokens_out=reply.tokens_out,
                           tokens_cached=reply.tokens_cached, llm_calls=1,
                           wall_s=meter.clock() - start))
        seen = _call_ids(messages)  # ids already in the (possibly shared) history
        calls: list[ToolCall] = []
        for tc in reply.tool_calls:
            call_id = tc.get("id") or ""
            if not call_id or call_id in seen:
                call_id = _fresh_id(loop, seen)
            seen.add(call_id)
            call = ToolCall(id=call_id, name=tc["name"], args=dict(tc.get("args") or {}))
            if tc.get("error"):
                call["error"] = str(tc["error"])
            calls.append(call)
        if not calls and SUBMIT in self.exit_tools and SUBMIT in self.offered:
            final = trailing_json_object(reply.text)
            if final is not None:  # the shared output format says "end with a JSON object"
                calls.append(ToolCall(id=_fresh_id(loop, seen), name=SUBMIT, args=final))
        messages.append({"role": "assistant", "content": reply.text,
                         "tool_calls": [dict(c) for c in calls]})
        if calls:
            return {"messages": messages, "pending": calls, "no_tool_streak": 0}
        streak = state.get("no_tool_streak", 0) + 1
        if streak >= MAX_NO_TOOL_REPLIES:
            return {"messages": messages, "pending": [], "no_tool_streak": streak,
                    "stopped_by": "no_tool",
                    "reason": f"{streak} consecutive replies without a tool call"}
        messages.append({"role": "user", "content": nudge(self.exit_tools)})
        return {"messages": messages, "pending": [], "no_tool_streak": streak}

    def tools_step(self, state: LoopState) -> LoopState:
        meter = self.loop.meter
        messages = list(state["messages"])
        update: LoopState = {"pending": []}
        stopped: StopReason | None = None
        skipped = ""
        for call in state.get("pending", []):
            if stopped is not None:
                messages.append(self._message(call, skipped))
                continue
            try:
                meter.require(tool_calls=1)
            except BudgetExhausted as exc:
                stopped = "budget"
                update["reason"] = str(exc)
                skipped = f"not executed: {exc}"
                messages.append(self._message(call, skipped))
                continue
            meter.charge(Usage(tool_calls=1))
            start = meter.clock()
            text, ok, out, args = self._execute(call)
            meter.charge(Usage(wall_s=meter.clock() - start))
            messages.append(self._message(call, text, out))
            if ok and call["name"] in self.exit_tools:
                stopped = "submit" if call["name"] == SUBMIT else "phase_exit"
                skipped = ("not executed: the run ended when submit succeeded"
                           if stopped == "submit" else
                           f"not executed: this phase ended when {call['name']} succeeded")
                update["exit_tool"] = call["name"]
                update["exit_args"] = args
                update["exit_data"] = out.data if out else None
        update["messages"] = messages
        if stopped is not None:
            update["stopped_by"] = stopped
        return update

    def _message(self, call: ToolCall, text: str, out: ToolOutput | None = None) -> Message:
        """The tool message the model sees; ``render_result`` applies to every one of
        them (results, harness errors and refusals alike)."""
        render = self.loop.render_result
        if render is not None:
            shown = ToolOutput(**{**out.__dict__, "text": text}) if out else ToolOutput(text=text)
            tool = self.offered.get(call["name"])
            text = render(tool if tool is not None else call["name"], shown)
        return _tool_message(call, text)

    def _execute(self, call: ToolCall) -> tuple[str, bool, ToolOutput | None, dict[str, Any]]:
        """Run one tool call; every failure becomes an error result (capped, unrendered)."""
        loop = self.loop
        name, args = call["name"], dict(call["args"])
        tool = self.offered.get(name)
        kind = tool.kind if tool else "other"
        with loop.tracer.tool_call(agent=loop.agent, tool=name, kind=kind) as span:
            if call.get("error"):
                err = (f"error: the arguments of your {name!r} call could not be parsed "
                       f"({call.get('error')}); send the call again with valid JSON arguments")
                span.finish(args, None, err)
                return cap_text(err), False, None, args
            if tool is None:
                err = (f"error: tool {name!r} is not available here; "
                       f"available tools: {sorted(self.offered)}")
                span.finish(args, None, err)
                return cap_text(err), False, None, args
            try:
                parsed = tool.parse(args)
                args = parsed.model_dump(mode="json")
                out = tool.invoke(parsed)
                if loop.on_tool_output is not None:
                    # the harness sees the full output (e.g. data); it may amend or refuse
                    out = loop.on_tool_output(name, out) or out
            except ValidationError as exc:
                err = f"error: invalid arguments for {name}: {_validation_summary(exc)}"
                span.finish(args, None, err)
                return cap_text(err), False, None, args
            except tool.fatal:
                span.finish(args, None, "fatal")
                raise
            except ToolError as exc:
                err = f"error: {exc}"
                meta = ToolOutput(text="", attributes=exc.attributes) if exc.attributes else None
                span.finish(args, meta, err)
                return cap_text(err), False, None, args
            except Exception as exc:  # noqa: BLE001 - a tool crash is reported, never raised
                err = f"error: {name} failed: {type(exc).__name__}: {exc}"
                span.finish(args, None, err)
                return cap_text(err), False, None, args
            span.finish(args, out, None)
        return cap_text(out.text), True, out, args


_FENCED = re.compile(r"```(?:json)?\s*(\{.*\})\s*```\s*$", re.DOTALL | re.IGNORECASE)
_MAX_FALLBACK_CHARS = 64 * 1024


def trailing_json_object(text: str) -> dict[str, Any] | None:
    """The JSON object a reply ends with (optionally in a ```json fence), else None.

    The submit fallback: a model that follows the shared output-format text
    literally ends its reply with the JSON object instead of calling submit.
    """
    body = text.strip()
    fenced = _FENCED.search(body)
    if fenced:
        body = fenced.group(1)
    body = body[-_MAX_FALLBACK_CHARS:]
    if not body.endswith("}"):
        return None
    decoder = json.JSONDecoder()
    for i, ch in enumerate(body):
        if ch != "{":
            continue
        try:
            obj, end = decoder.raw_decode(body, i)
        except (ValueError, RecursionError):  # QA2-6: deep nesting is not an object for us
            continue
        if end == len(body) and isinstance(obj, dict):
            return obj
    return None


def _fresh_id(loop: BlueLoop, seen: set[str]) -> str:
    call_id = loop.next_call_id()
    while call_id in seen:
        call_id = loop.next_call_id()
    return call_id


def _call_ids(messages: Iterable[Message]) -> set[str]:
    return {str(tc.get("id")) for m in messages for tc in (m.get("tool_calls") or ())
            if isinstance(tc, Mapping) and tc.get("id")}


def _tool_message(call: ToolCall, text: str) -> Message:
    return {"role": "tool", "tool_call_id": call["id"], "name": call["name"], "content": text}


def _validation_summary(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or '<args>'}: {e['msg']}" for e in exc.errors()
    )


class BlueLoop:
    """One agent conversation over the shared tools, budget and tracer.

    The loop, its tools' context and every span share ONE meter and ONE tracer:
    a tool bound to a context (``BlueTool.context``) must use the loop's meter and
    tracer, or the loop refuses to start. :meth:`for_context` builds a loop from
    a context. Without an explicit ``meter``/``tracer`` the loop takes them from
    ``context`` or, failing that, from its tools' shared context.

    ``render_result`` (optional) turns a successful tool output into the text the
    model sees; the ``spotlight`` comment policy uses it for its envelope
    (:func:`ares.blue.prompts.result_renderer`). ``on_tool_output`` (optional) is
    called with every successful tool output, so an arm can read structured results
    (e.g. the sweep arm records every ``sweep_query`` hit from ``ToolOutput.data``).
    """

    def __init__(
        self,
        llm: LLMBackend,
        tools: Mapping[str, BlueTool] | Iterable[BlueTool],
        meter: BudgetMeter | None = None,
        tracer: LoopTracer | None = None,
        agent: str = "main",
        *,
        context: MeteredContext | None = None,
        render_result: ResultRenderer | None = None,
        on_tool_output: ToolOutputHook | None = None,
    ) -> None:
        self.llm = llm
        self.on_tool_output = on_tool_output
        self.tools = dict(tools) if isinstance(tools, Mapping) else {t.name: t for t in tools}
        if context is None:
            context = next((t.context for t in self.tools.values() if t.context), None)
        if meter is None:
            if context is None:
                raise ValueError("a BlueLoop needs a meter or a tool context")
            meter = context.meter
        if tracer is None:
            tracer = context.tracer if context is not None else NullTracer()
        self.meter = meter
        self.tracer: LoopTracer = tracer
        self.agent = agent
        self.render_result = render_result
        self._ids = 0  # tool-call ids the loop assigns: unique across all of its runs
        for name, tool in sorted(self.tools.items()):
            ctx = tool.context
            if ctx is not None and (ctx.meter is not meter or ctx.tracer is not tracer):
                raise ValueError(f"tool {name!r} is bound to a context with a different "
                                 "meter or tracer than this loop; build one toolkit per "
                                 "context and the loop with BlueLoop.for_context")

    def next_call_id(self) -> str:
        self._ids += 1
        return f"call_{self._ids}"

    @classmethod
    def for_context(
        cls,
        llm: LLMBackend,
        context: MeteredContext,
        tools: Mapping[str, BlueTool] | Iterable[BlueTool],
        agent: str = "main",
        *,
        render_result: ResultRenderer | None = None,
        on_tool_output: ToolOutputHook | None = None,
    ) -> BlueLoop:
        """A loop on ``context``'s meter and tracer (the tools must be bound to it)."""
        return cls(llm, tools, context.meter, context.tracer, agent, context=context,
                   render_result=render_result, on_tool_output=on_tool_output)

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
            error_kind=state.get("error_kind"),
        )
