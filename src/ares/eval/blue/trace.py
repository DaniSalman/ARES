"""Normalized trace schema and the OTel converter for ARES arms (task 1.6).

Spec: "Optional-tool ablations" (localisation metrics are computed "from a
normalized trace, converted per arm"). Each arm's native trace is converted to
:class:`NormalizedTrace`; the baseline harness gets its own converter in 5.1b.

OTel mapping (ARES arms). One span per agent step:

- ``gen_ai.operation.name == "chat"`` (or a ``gen_ai.request.model`` attribute)
  marks an LLM call; ``gen_ai.usage.input_tokens`` / ``output_tokens`` give tokens.
- ``gen_ai.tool.name`` (or ``gen_ai.operation.name == "execute_tool"``) marks a
  tool call. ARES tools add ``ares.tool.args`` (JSON), ``ares.tool.kind``
  (read / search / edit / write / shell / run_tests / retest / code_graph / submit),
  ``ares.files_read``, ``ares.files_edited`` (JSON lists of
  ``{"path", "start", "end"}``) and ``ares.bytes_read``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ToolKind = Literal[
    "read", "search", "list", "edit", "write", "shell", "run_tests", "retest",
    "code_graph", "submit", "other",
]
_TOOL_KINDS = set(ToolKind.__args__)  # type: ignore[attr-defined]


class FileSpan(BaseModel):
    """A file touched by a step; ``start``/``end`` are 1-based lines, None = whole file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    start: int | None = None
    end: int | None = None

    def overlaps(self, file: str, start: int, end: int) -> bool:
        """True if this span touches ``file`` lines ``start..end`` (localisation, task 2.5a)."""
        if self.path != file:
            return False
        if self.start is None or self.end is None:
            return True
        return self.start <= end and start <= self.end


class TraceEvent(BaseModel):
    """One step of an arm's trajectory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step: int = Field(ge=0)
    ts: float  # seconds since the epoch (start of the step)
    duration_s: float = 0.0
    kind: Literal["llm_call", "tool_call"]
    tool: str | None = None
    tool_kind: ToolKind | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    files_read: tuple[FileSpan, ...] = ()
    files_edited: tuple[FileSpan, ...] = ()
    bytes_read: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    agent: str = "main"  # sub-agent / role for multi-agent arms
    # llm_call: the model the provider says answered, and its system fingerprint
    # ("" when not reported, or a trace written before the fields existed)
    response_model: str = ""
    system_fingerprint: str = ""


class NormalizedTrace(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    arm: str
    events: tuple[TraceEvent, ...] = ()

    @property
    def tool_calls(self) -> tuple[TraceEvent, ...]:
        return tuple(e for e in self.events if e.kind == "tool_call")

    def write(self, path: str | Path) -> None:
        """Write as JSONL: a header line, then one event per line."""
        with Path(path).open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({"run_id": self.run_id, "arm": self.arm}) + "\n")
            for e in self.events:
                fh.write(e.model_dump_json() + "\n")

    def response_identities(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Distinct (sorted) response models and system fingerprints of the LLM calls."""
        calls = [e for e in self.events if e.kind == "llm_call"]
        return (tuple(sorted({e.response_model for e in calls if e.response_model})),
                tuple(sorted({e.system_fingerprint for e in calls if e.system_fingerprint})))

    @classmethod
    def read(cls, path: str | Path) -> NormalizedTrace:
        lines = [ln for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]
        head = json.loads(lines[0])
        events = tuple(TraceEvent.model_validate_json(ln) for ln in lines[1:])
        return cls(run_id=head["run_id"], arm=head["arm"], events=events)


# --------------------------------------------------------------------------- #
# OTel -> normalized
# --------------------------------------------------------------------------- #


def _attrs(span: Mapping[str, Any]) -> dict[str, Any]:
    raw = span.get("attributes") or {}
    if isinstance(raw, list):  # OTLP JSON: [{"key": k, "value": {"stringValue": v}}]
        out: dict[str, Any] = {}
        for kv in raw:
            val = kv.get("value", {})
            out[kv["key"]] = next(iter(val.values())) if isinstance(val, dict) and val else val
        return out
    return dict(raw)


def _ns(span: Mapping[str, Any], *keys: str) -> float | None:
    for k in keys:
        v = span.get(k)
        if v is not None:
            return float(v) / 1e9 if float(v) > 1e12 else float(v)
    return None


def _json_list(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, dict):
        value = [value]
    return [v if isinstance(v, dict) else {"path": str(v)} for v in value]


def _spans_of(files: Any) -> tuple[FileSpan, ...]:
    return tuple(FileSpan.model_validate(f) for f in _json_list(files))


def from_otel(spans: Iterable[Mapping[str, Any]], *, run_id: str, arm: str) -> NormalizedTrace:
    """Convert OTel spans (SDK ``to_json`` dicts or OTLP JSON) into a trace.

    Spans that are neither an LLM call nor a tool call (e.g. a run root span) are
    skipped. Events are ordered by start time.
    """
    rows: list[tuple[float, TraceEvent]] = []
    for span in spans:
        a = _attrs(span)
        op = a.get("gen_ai.operation.name")
        tool = a.get("gen_ai.tool.name")
        start = _ns(span, "start_time_unix_nano", "startTimeUnixNano", "start_time") or 0.0
        end = _ns(span, "end_time_unix_nano", "endTimeUnixNano", "end_time") or start
        ts = start
        duration_s = max(0.0, end - start)
        tokens_in = int(a.get("gen_ai.usage.input_tokens", 0) or 0)
        tokens_out = int(a.get("gen_ai.usage.output_tokens", 0) or 0)
        agent = str(a.get("ares.agent", "main"))
        if tool is not None or op == "execute_tool":
            kind = str(a.get("ares.tool.kind", "other"))
            raw_args = a.get("ares.tool.args") or {}
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            event = TraceEvent.model_validate(
                {
                    "step": 0,
                    "ts": ts,
                    "duration_s": duration_s,
                    "kind": "tool_call",
                    "tool": str(tool or span.get("name", "")),
                    "tool_kind": kind if kind in _TOOL_KINDS else "other",
                    "args": args,
                    "files_read": _spans_of(a.get("ares.files_read")),
                    "files_edited": _spans_of(a.get("ares.files_edited")),
                    "bytes_read": int(a.get("ares.bytes_read", 0) or 0),
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "agent": agent,
                }
            )
            rows.append((start, event))
        elif op == "chat" or "gen_ai.request.model" in a:
            event = TraceEvent(
                step=0,
                ts=ts,
                duration_s=duration_s,
                kind="llm_call",
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                agent=agent,
                response_model=str(a.get("gen_ai.response.model", "") or ""),
                system_fingerprint=str(
                    a.get("gen_ai.openai.response.system_fingerprint", "") or ""),
            )
            rows.append((start, event))
    rows.sort(key=lambda r: r[0])
    events = tuple(ev.model_copy(update={"step": i}) for i, (_, ev) in enumerate(rows))
    return NormalizedTrace(run_id=run_id, arm=arm, events=events)
