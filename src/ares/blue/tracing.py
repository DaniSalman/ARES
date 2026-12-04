"""OpenTelemetry tracing for Blue runs and normalized-trace export (task 3.2b).

Spec "Shared loop with budget and usage": the loop exports a trace in the eval
protocol's normalized schema. :class:`RunTracer` is a
:class:`~ares.blue.loop.LoopTracer` over a per-run ``TracerProvider`` (never the
global one) with an in-memory exporter. Every LLM call and every tool call is
one span carrying exactly the attributes
:func:`ares.eval.blue.trace.from_otel` parses:

- LLM spans: ``gen_ai.operation.name="chat"``, ``gen_ai.request.model``,
  ``gen_ai.usage.input_tokens`` / ``output_tokens``, ``ares.agent``, plus
  ``ares.cost_usd`` (0 when the backend cannot price the call), and
  ``gen_ai.response.model`` / ``gen_ai.openai.response.system_fingerprint``
  (what the provider says answered) when the provider reports them;
- tool spans: ``gen_ai.operation.name="execute_tool"``, ``gen_ai.tool.name``,
  ``ares.tool.kind``, ``ares.tool.args`` (JSON), ``ares.files_read`` /
  ``ares.files_edited`` (JSON lists of ``{path, start, end}``),
  ``ares.bytes_read``, ``ares.agent``, plus any tool attributes (e.g.
  ``ares.view`` for ``read``).

Latency is the span timing. Tool *results* are never recorded, so file contents
and retest internals stay out of the trace. Tool *arguments* are recorded (an
``edit``'s strings are lab code).

Optional OTLP export (add-agentops-devsecops-deploy, design 1): spans leave the
process only when an endpoint is set (``ARES_OTLP_ENDPOINT``, else
``OTEL_EXPORTER_OTLP_ENDPOINT``) AND ``ARES_ALLOW_TRACE_EXPORT=1``; see
:func:`export_processors_from_env` and ``docs/observability.md``. The default
is no export.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from ares.blue.loop import LLMReply, ToolOutput
from ares.eval.blue.trace import NormalizedTrace, from_otel

TRACER_NAME = "ares.blue"
ENDPOINT_VARS = ("ARES_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_ENDPOINT")
CONSENT_VAR = "ARES_ALLOW_TRACE_EXPORT"
TRACES_PATH = "/v1/traces"


class TraceExportUnavailable(RuntimeError):  # noqa: N818 - a refusal, named for what it means
    """Trace export was requested but the ``[observability]`` extra is not installed."""


def export_endpoint(env: Mapping[str, str] | None = None) -> str | None:
    """The OTLP/HTTP traces URL if export is enabled, else ``None``.

    Enabled only with an endpoint AND ``ARES_ALLOW_TRACE_EXPORT=1``; an endpoint
    without a path gets ``/v1/traces`` (the OTel convention for the base variable).
    """
    env = os.environ if env is None else env
    endpoint = next((v.strip() for k in ENDPOINT_VARS if (v := env.get(k, "")).strip()), "")
    if not endpoint or env.get(CONSENT_VAR, "").strip() != "1":
        return None
    endpoint = endpoint.rstrip("/")
    return endpoint if endpoint.endswith(TRACES_PATH) else endpoint + TRACES_PATH


def export_processors_from_env(env: Mapping[str, str] | None = None) -> tuple[SpanProcessor, ...]:
    """The extra span processors the environment asks for: ``()`` by default.

    When enabled (:func:`export_endpoint`): one ``BatchSpanProcessor`` over an
    OTLP/HTTP exporter. Headers (e.g. Langfuse auth) come from the standard
    ``OTEL_EXPORTER_OTLP_HEADERS``, which the exporter reads itself; ARES never
    reads or logs them. Raises :class:`TraceExportUnavailable` when export is
    enabled but the exporter package is missing.
    """
    url = export_endpoint(env)
    if url is None:
        return ()
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    except ImportError as exc:
        raise TraceExportUnavailable(
            f"{CONSENT_VAR}=1 and an OTLP endpoint are set, but the exporter is not "
            "installed: pip install -e '.[observability]' (or unset the variables)") from exc
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    return (BatchSpanProcessor(OTLPSpanExporter(endpoint=url)),)


def make_provider(
    extra_processors: Sequence[SpanProcessor] = (),
) -> tuple[TracerProvider, InMemorySpanExporter]:
    """A fresh per-run provider: in-memory export first, then ``extra_processors``."""
    provider = TracerProvider(resource=Resource.create({"service.name": "ares-blue"}))
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    for proc in extra_processors:
        provider.add_span_processor(proc)
    return provider, exporter


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


class _LLMSpan:
    def __init__(self, span: Span) -> None:
        self._span = span

    def finish(self, reply: LLMReply, error: str | None = None) -> None:
        self._span.set_attributes({
            "gen_ai.usage.input_tokens": reply.tokens_in,
            "gen_ai.usage.output_tokens": reply.tokens_out,
            "ares.cost_usd": float(reply.cost_usd),
        })
        if reply.response_model:  # OTel GenAI semconv; absent when the provider is silent
            self._span.set_attribute("gen_ai.response.model", reply.response_model)
        if reply.system_fingerprint:
            self._span.set_attribute("gen_ai.openai.response.system_fingerprint",
                                     reply.system_fingerprint)
        if error is not None:  # the exception type only, never its message
            self._span.set_attribute("error.type", error)
            self._span.set_status(Status(StatusCode.ERROR))


class _ToolSpan:
    def __init__(self, span: Span) -> None:
        self._span = span

    def finish(
        self, args: Mapping[str, Any], output: ToolOutput | None, error: str | None
    ) -> None:
        attrs: dict[str, Any] = {"ares.tool.args": _json(dict(args))}
        if output is not None:
            attrs.update({
                "ares.files_read": _json([dict(f) for f in output.files_read]),
                "ares.files_edited": _json([dict(f) for f in output.files_edited]),
                "ares.bytes_read": int(output.bytes_read),
                **dict(output.attributes),
            })
        else:
            attrs.update({"ares.files_read": "[]", "ares.files_edited": "[]",
                          "ares.bytes_read": 0})
        self._span.set_attributes(attrs)
        if error is not None:
            self._span.set_status(Status(StatusCode.ERROR))  # no text: it may echo data


class RunTracer:
    """One run's tracer: spans for every LLM and tool call, exportable as a NormalizedTrace."""

    def __init__(
        self,
        *,
        extra_processors: Sequence[SpanProcessor] | None = None,
        clock_ns: Callable[[], int] = time.time_ns,
    ) -> None:
        # None: whatever the environment opted into (nothing by default); a sequence
        # (even ``()``) overrides the environment.
        if extra_processors is None:
            extra_processors = export_processors_from_env()
        self.provider, self.exporter = make_provider(extra_processors)
        self._tracer = self.provider.get_tracer(TRACER_NAME)
        self._clock_ns = clock_ns
        self._last_ns = 0
        self.step = -1

    def _start(self) -> int:
        # Strictly increasing start times keep from_otel's order equal to the step order.
        t = max(self._clock_ns(), self._last_ns + 1)
        self._last_ns = t
        return t

    @contextmanager
    def _span(self, name: str, attrs: Mapping[str, Any]) -> Iterator[Span]:
        self.step += 1
        start = self._start()
        span = self._tracer.start_span(name, start_time=start, attributes=dict(attrs))
        try:
            yield span  # type: ignore[misc]
        finally:
            end = max(self._clock_ns(), start)
            self._last_ns = max(self._last_ns, end)
            span.end(end_time=end)

    @contextmanager
    def llm_call(self, *, agent: str, model: str) -> Iterator[_LLMSpan]:
        with self._span(f"chat {model}", {"gen_ai.operation.name": "chat",
                                          "gen_ai.request.model": model,
                                          "ares.agent": agent}) as span:
            yield _LLMSpan(span)

    @contextmanager
    def tool_call(self, *, agent: str, tool: str, kind: str) -> Iterator[_ToolSpan]:
        with self._span(f"execute_tool {tool}", {"gen_ai.operation.name": "execute_tool",
                                                 "gen_ai.tool.name": tool,
                                                 "ares.tool.kind": kind,
                                                 "ares.agent": agent}) as span:
            yield _ToolSpan(span)

    def finished_spans(self) -> tuple[ReadableSpan, ...]:
        return tuple(self.exporter.get_finished_spans())

    def span_dicts(self) -> list[dict[str, Any]]:
        """Finished spans as the dicts :func:`from_otel` reads (times in Unix ns)."""
        return [{"name": s.name, "start_time_unix_nano": s.start_time,
                 "end_time_unix_nano": s.end_time, "attributes": dict(s.attributes or {})}
                for s in self.finished_spans()]

    def normalized(self, run_id: str, arm: str) -> NormalizedTrace:
        return from_otel(self.span_dicts(), run_id=run_id, arm=arm)

    def export_trace(self, path: str | Path, run_id: str, arm: str) -> NormalizedTrace:
        """Convert with :func:`from_otel` and write the NormalizedTrace JSONL to ``path``."""
        trace = self.normalized(run_id, arm)
        trace.write(path)
        return trace

    def flush(self, timeout_ms: int = 10_000) -> bool:
        """Push buffered spans to any opted-in exporter (a no-op without one)."""
        return self.provider.force_flush(timeout_ms)

    def shutdown(self) -> None:
        self.provider.shutdown()
