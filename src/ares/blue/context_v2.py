"""v2-only context management: older tool observations are compacted (round-2 tuning, item 2).

Round 1: 11 of the 54 v2 runs ended on the 1,700,000-token ceiling (frozen arms: 4 of 81). The
loop sends the whole conversation on every model call, so a run's input tokens grow with the
SQUARE of its calls: reading a few 13 KB files early and then making 40 more calls re-sent those
files 40 times (prompt 4K tokens at call 1, 64K at call 39). This module bounds the growth.

:class:`CompactingLLM` wraps the model client of a v2 arm. On every ``complete`` it rewrites the
messages it forwards (never the loop's own history, which stays complete and append-only, so the
loop's accounting, the trace and the held diff are untouched; ``loop.py`` and the frozen arms are
not changed):

- the system prompt and every ``user`` message are PINNED: the report, the file listing and the
  repo map (the graph map) in the first message, and the phase briefs of the sweep arm (the
  plan); so are the exit calls and results of ``finish_*``, ``back_to_patch`` and ``submit``
  (the sink hypotheses, the invariant, the triage) and nothing in them is cut;
- the last K tool observations stay FULL (K to K + step - 1: the boundary moves ``step``
  observations at a time so a provider's prompt-prefix cache is rewritten only every ``step``
  calls, not on every call);
- an older observation longer than ``min_compact`` characters becomes a head + tail stub with
  a one-line marker saying how many characters were left out and that the tool can be run again;
  a ``graph_query`` result keeps a longer head (structure is the model's map of the code);
- the ``sweep_query`` results of the Sweep phase stay whole until the triage is recorded (the
  model may triage only the hits it was shown, and the tool is capped);
- an observation older than ``keep_full + elide_after`` observations becomes one marker line
  naming the tool and its first line;
- in older assistant messages a string argument longer than ``arg_cap`` characters (a whole-file
  ``write``, a heredoc script) and a long reply text are cut to head + tail the same way.

A message is compacted deterministically from its position, so a compacted message never
changes again except full to stub to marker, and the per-call growth of the prompt after the
windows fill is bounded by the stub and marker sizes, not by what a tool returned. The model is
told nothing about budget or tokens: the markers describe the text only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ares.blue.loop import LLMBackend, LLMReply, Message
from ares.blue.tools.v2_diag import V2Diagnostics

PINNED_TOOL_PREFIXES = ("finish_",)
PINNED_TOOLS = frozenset({"back_to_patch", "submit"})
GRAPH_TOOL = "graph_query"
SWEEP_QUERY = "sweep_query"
FINISH_ANALYSIS = "finish_analysis"
FINISH_SWEEP = "finish_sweep"


@dataclass(frozen=True)
class CompactionPolicy:
    keep_full: int = 4  # the last tool observations kept whole (up to keep_full + step - 1)
    step: int = 2  # the compaction boundary moves this many observations at a time
    min_compact: int = 700  # an older observation at most this long is kept whole
    head: int = 260  # characters kept from the start of a compacted observation
    tail: int = 140  # ... and from its end
    graph_head: int = 1500  # a graph_query result keeps more of its start
    elide_after: int = 14  # observations older than keep_full + this become one line
    arg_cap: int = 320  # a string argument of an older assistant call, cut beyond this
    arg_head: int = 140
    arg_tail: int = 80
    text_cap: int = 1200  # an older assistant reply text, cut beyond this
    text_head: int = 500
    text_tail: int = 300

    def __post_init__(self) -> None:
        if self.keep_full < 1 or self.step < 1 or self.elide_after < 1:
            raise ValueError("keep_full, step and elide_after must be at least 1")


@dataclass
class CompactionStats:
    calls: int = 0
    observations_compacted: int = 0  # as of the last call: stubbed observations
    observations_elided: int = 0  # ... and observations reduced to one line
    chars_saved: int = 0
    max_prompt_chars: int = 0  # the largest prompt actually forwarded, in characters
    last_in_chars: int = 0
    last_out_chars: int = 0
    per_call: list[tuple[int, int]] = field(default_factory=list)  # (chars in, chars out)


def _is_pinned_tool(name: str) -> bool:
    return name in PINNED_TOOLS or name.startswith(PINNED_TOOL_PREFIXES)


def _succeeded(m: Mapping[str, Any], name: str) -> bool:
    """``m`` is the result of a call to ``name`` that was not refused (a refusal or an error
    text starts with ``error:``)."""
    return (m.get("role") == "tool" and m.get("name") == name
            and not str(m.get("content") or "").lstrip().startswith("error:"))


def sweep_window(msgs: Sequence[Mapping[str, Any]]) -> range:
    """The message indices of the Sweep phase of a phased conversation while it is open (after
    a successful ``finish_analysis`` result, with no successful ``finish_sweep`` result yet),
    empty in any other conversation and once the triage is recorded. QA (round-2 tuning): the
    sweep candidates the model must triage are the results of its ``sweep_query`` calls; the
    triage may name only hits it was shown, a hit it left out is auto-triaged "unsure" and never
    patched, and ``sweep_query`` itself is capped (it cannot be run again). A result cut to a
    stub while the triage is still to be written would hide candidates the model cannot get
    back, so those results stay whole until the triage is recorded (at most
    ``sweep_query_cap`` of them).
    """
    start = None
    for i, m in enumerate(msgs):
        if _succeeded(m, FINISH_ANALYSIS):
            start = i
    if start is None:
        return range(0)
    if any(_succeeded(msgs[i], FINISH_SWEEP) for i in range(start + 1, len(msgs))):
        return range(0)  # the triage is recorded: the hits are in the pinned finish_sweep call
    return range(start + 1, len(msgs))


def _cut(text: str, head: int, tail: int, what: str) -> str:
    """``head`` + a marker + ``tail`` of ``text`` (the whole text when cutting saves nothing)."""
    left = len(text) - head - tail
    if left <= 0:
        return text
    return (f"{text[:head]}\n[ARES context: {left} characters of this {what} left out"
            f"{'; run the tool again if you need them' if what == 'earlier result' else ''}]\n"
            f"{text[len(text) - tail:] if tail else ''}")


_ENVELOPE_OPEN = "<untrusted_code"
_ENVELOPE_CLOSE = "\n</untrusted_code>"


def _enveloped(text: str, fn: Any) -> str:
    """``fn(body)`` applied to the body of an ``<untrusted_code>`` envelope (the ``spotlight``
    comment policy), with the opening and closing lines kept, so a compacted result is still
    one closed envelope; any other text is passed to ``fn`` whole."""
    if text.startswith(_ENVELOPE_OPEN) and text.endswith(_ENVELOPE_CLOSE):
        opening, _, rest = text.partition("\n")
        if len(rest) >= len(_ENVELOPE_CLOSE):
            return f"{opening}\n{fn(rest[:len(rest) - len(_ENVELOPE_CLOSE)])}{_ENVELOPE_CLOSE}"
    return str(fn(text))


def _first_line(text: str, limit: int = 100) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line[:limit]
    return ""


def _shorten(value: Any, policy: CompactionPolicy) -> Any:
    """``value`` with every long string cut (dicts and lists are walked)."""
    if isinstance(value, str):
        if len(value) > policy.arg_cap:
            return _cut(value, policy.arg_head, policy.arg_tail, "argument")
        return value
    if isinstance(value, dict):
        return {k: _shorten(v, policy) for k, v in value.items()}
    if isinstance(value, list):
        return [_shorten(v, policy) for v in value]
    return value


def prompt_chars(messages: Sequence[Mapping[str, Any]]) -> int:
    """The size of a prompt in characters (content and call arguments)."""
    total = 0
    for m in messages:
        total += len(str(m.get("content") or ""))
        for tc in m.get("tool_calls") or ():
            total += len(str(tc.get("args", ""))) + len(str(tc.get("name", "")))
    return total


def compact_messages(messages: Sequence[Message], policy: CompactionPolicy | None = None,
                     stats: CompactionStats | None = None) -> list[Message]:
    """``messages`` as the model is shown them: older observations compacted (see the module
    docstring). Pure: the input list and its dicts are never changed."""
    policy = policy or CompactionPolicy()
    msgs = list(messages)
    obs = [i for i, m in enumerate(msgs)
           if m.get("role") == "tool" and not _is_pinned_tool(str(m.get("name", "")))]
    n_old = max(0, len(obs) - policy.keep_full)
    n_old = n_old // policy.step * policy.step  # in steps: the prefix is rewritten every `step`
    n_elide = max(0, len(obs) - policy.keep_full - policy.elide_after)
    n_elide = n_elide // policy.step * policy.step
    out: list[Message] = list(msgs)
    if n_old == 0:
        return out
    compacted = elided = 0
    sweep = sweep_window(msgs)
    for rank, i in enumerate(obs[:n_old]):
        m = msgs[i]
        if i in sweep and m.get("name") == SWEEP_QUERY:
            continue  # the candidates still to be triaged stay whole
        text = str(m.get("content") or "")
        name = str(m.get("name", "tool"))
        if rank < n_elide:
            if len(text) <= 160:
                continue
            out[i] = {**m, "content": _enveloped(text, lambda body, n=name, t=text: (
                f"[ARES context: earlier {n} result, {len(t)} characters, left out. It began: "
                f"{_first_line(body)!r}. Run the tool again if you need it.]"))}
            elided += 1
        elif len(text) > policy.min_compact:
            head = policy.graph_head if name == GRAPH_TOOL else policy.head
            tail = 0 if name == GRAPH_TOOL else policy.tail
            out[i] = {**m, "content": _enveloped(
                text, lambda body, h=head, t=tail: _cut(body, h, t, "earlier result"))}
            compacted += 1
    # assistant messages older than the one that issued the first full observation
    first_full = obs[n_old] if n_old < len(obs) else len(msgs)
    cut = first_full
    while cut > 0 and msgs[cut - 1].get("role") == "tool":
        cut -= 1
    cut = max(cut - 1, 0)  # the assistant message that issued the first full observation stays
    for i in range(cut):
        m = msgs[i]
        if m.get("role") != "assistant":
            continue
        calls = m.get("tool_calls") or []
        if any(_is_pinned_tool(str(tc.get("name", ""))) for tc in calls):
            continue
        new = dict(m)
        text = str(m.get("content") or "")
        if len(text) > policy.text_cap:
            new["content"] = _cut(text, policy.text_head, policy.text_tail, "earlier reply")
        if calls:
            new["tool_calls"] = [{**tc, "args": _shorten(tc.get("args", {}), policy)}
                                 if isinstance(tc.get("args"), dict) else dict(tc)
                                 for tc in calls]
        out[i] = new
    if stats is not None:
        stats.observations_compacted, stats.observations_elided = compacted, elided
    return out


class CompactingLLM:
    """A model client that forwards the compacted conversation (see :func:`compact_messages`).

    Everything but ``complete`` is the inner client's (``model_name``, ``max_output_tokens``, a
    test fake's ``calls``), as for :class:`ares.eval.blue.v2_runstats.MeteredLLM`.
    """

    def __init__(self, inner: LLMBackend, policy: CompactionPolicy | None = None,
                 diag: V2Diagnostics | None = None) -> None:
        self._inner = inner
        self._policy = policy or CompactionPolicy()
        self._diag = diag
        self.stats = CompactionStats()
        self.model_name = inner.model_name

    def complete(self, messages: Sequence[Message], tool_schemas: Sequence[Mapping[str, Any]],
                 *, max_tokens: int | None = None, timeout: float | None = None) -> LLMReply:
        sent = messages
        try:
            sent = compact_messages(messages, self._policy, self.stats)
        except Exception:  # noqa: BLE001 - fail open: a bug here sends the full conversation
            if self._diag is not None:
                self._diag.guard_error()
        before, after = prompt_chars(messages), prompt_chars(sent)
        s = self.stats
        s.calls += 1
        s.chars_saved += max(0, before - after)
        s.max_prompt_chars = max(s.max_prompt_chars, after)
        s.per_call.append((before, after))
        if self._diag is not None:
            self._diag.context.update(
                compactions=s.calls, observations_compacted=s.observations_compacted,
                observations_elided=s.observations_elided, chars_saved=s.chars_saved,
                max_prompt_chars=s.max_prompt_chars)
        return self._inner.complete(sent, tool_schemas, max_tokens=max_tokens, timeout=timeout)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._inner, name)
