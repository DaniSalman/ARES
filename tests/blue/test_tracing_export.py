"""Opt-in OTLP trace export (add-agentops-devsecops-deploy, task 1.1).

Spans leave the process only with an endpoint AND ARES_ALLOW_TRACE_EXPORT=1.
The live tests use a throwaway OTLP/HTTP receiver on 127.0.0.1 (loopback only).
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from ares.blue import tracing
from ares.blue.loop import LLMReply
from ares.blue.tracing import (
    CONSENT_VAR,
    ENDPOINT_VARS,
    RunTracer,
    TraceExportUnavailable,
    export_endpoint,
    export_processors_from_env,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (*ENDPOINT_VARS, CONSENT_VAR):
        monkeypatch.delenv(var, raising=False)


def _processors(t: RunTracer) -> tuple[object, ...]:
    return tuple(t.provider._active_span_processor._span_processors)  # noqa: SLF001


class _Receiver:
    """A minimal OTLP/HTTP receiver: records every POST (path, content type, body)."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server API
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                outer.requests.append((self.path, self.headers.get("Content-Type", ""), body))
                self.send_response(200)
                self.send_header("Content-Type", "application/x-protobuf")
                self.end_headers()

            def log_message(self, *args: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def receiver() -> Iterator[_Receiver]:
    r = _Receiver()
    r.thread.start()
    try:
        yield r
    finally:
        r.server.shutdown()
        r.server.server_close()


def _one_llm_span(t: RunTracer) -> None:
    with t.llm_call(agent="main", model="test-model") as span:
        span.finish(LLMReply(text="ok", tokens_in=3, tokens_out=1))


def test_nothing_is_exported_by_default() -> None:
    assert export_endpoint({}) is None
    assert export_processors_from_env({}) == ()
    t = RunTracer()
    assert len(_processors(t)) == 1  # the in-memory exporter only
    t.shutdown()


@pytest.mark.parametrize("env", [
    {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:4318"},          # endpoint, no consent
    {"ARES_OTLP_ENDPOINT": "http://127.0.0.1:4318", CONSENT_VAR: "0"},
    {"ARES_OTLP_ENDPOINT": "http://127.0.0.1:4318", CONSENT_VAR: "true"},  # exactly "1"
    {CONSENT_VAR: "1"},                                                  # consent, no endpoint
    {"ARES_OTLP_ENDPOINT": "  ", CONSENT_VAR: "1"},
])
def test_half_configured_exports_nothing(env: dict[str, str]) -> None:
    assert export_endpoint(env) is None
    assert export_processors_from_env(env) == ()


@pytest.mark.parametrize(("raw", "url"), [
    ("http://127.0.0.1:4318", "http://127.0.0.1:4318/v1/traces"),
    ("http://127.0.0.1:4318/", "http://127.0.0.1:4318/v1/traces"),
    ("http://127.0.0.1:4318/v1/traces", "http://127.0.0.1:4318/v1/traces"),
    ("https://cloud.langfuse.com/api/public/otel",
     "https://cloud.langfuse.com/api/public/otel/v1/traces"),
])
def test_both_set_gives_one_batch_processor(raw: str, url: str) -> None:
    env = {"OTEL_EXPORTER_OTLP_ENDPOINT": raw, CONSENT_VAR: "1"}
    assert export_endpoint(env) == url
    procs = export_processors_from_env(env)
    assert len(procs) == 1 and isinstance(procs[0], BatchSpanProcessor)
    procs[0].shutdown()


def test_ares_endpoint_wins_over_otel_endpoint() -> None:
    env = {"ARES_OTLP_ENDPOINT": "http://127.0.0.1:1", "OTEL_EXPORTER_OTLP_ENDPOINT":
           "http://127.0.0.1:2", CONSENT_VAR: "1"}
    assert export_endpoint(env) == "http://127.0.0.1:1/v1/traces"


def test_enabled_without_the_extra_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules,
                        "opentelemetry.exporter.otlp.proto.http.trace_exporter", None)
    env = {"ARES_OTLP_ENDPOINT": "http://127.0.0.1:4318", CONSENT_VAR: "1"}
    with pytest.raises(TraceExportUnavailable, match=r"\[observability\]"):
        export_processors_from_env(env)


def test_explicit_processors_override_the_environment(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARES_OTLP_ENDPOINT", "http://127.0.0.1:4318")
    monkeypatch.setenv(CONSENT_VAR, "1")
    t = RunTracer(extra_processors=())
    assert len(_processors(t)) == 1
    t.shutdown()


def test_opted_in_spans_reach_a_local_receiver(
        receiver: _Receiver, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARES_OTLP_ENDPOINT", receiver.base)
    monkeypatch.setenv(CONSENT_VAR, "1")
    t = RunTracer()
    _one_llm_span(t)
    assert t.flush()
    t.shutdown()
    assert receiver.requests, "no OTLP request arrived"
    path, ctype, body = receiver.requests[0]
    assert path == "/v1/traces" and ctype == "application/x-protobuf"
    assert b"chat test-model" in body and b"ares-blue" in body


def test_endpoint_without_consent_sends_nothing(
        receiver: _Receiver, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", receiver.base)
    t = RunTracer()
    _one_llm_span(t)
    t.flush()
    t.shutdown()
    assert receiver.requests == []
    assert tracing.export_endpoint() is None
