# Observability: Blue run traces in Jaeger or Langfuse

> AUTHORIZATION & SCOPE: tracing changes nothing about what ARES may touch. Arm
> code still runs in `--network none` containers through `GuardedRunner` →
> `ScopeGuard`. The only thing that moves is the span export, which goes from
> the host eval process to the collector you name.

Every Blue run writes a normalized trace (JSONL) under `<out>/traces/`. That
file is always written and never leaves the machine. Exporting the same spans
over OTLP so that you can browse them in a trace viewer is **optional and off
by default**.

## What a span carries, and what it never carries

| Span | Attributes |
|------|------------|
| model call (`chat <model>`) | model name, input/output tokens, cost, agent label, timing |
| tool call (`execute_tool <tool>`) | tool name and kind, the tool's **arguments** as JSON, the files and line ranges read or edited, bytes read, agent label, timing |

- **Never recorded:**
  - tool *results*: file contents and command output;
  - model prompts and replies;
  - exception messages, since they can echo data;
  - API keys.
- **Recorded:** tool arguments. For `edit` these are the old and new strings,
  that is, lab source code. For `shell` they are the command line.

So exporting **sends lab code and file paths to the collector**. Do it only when
you are allowed to move that code to that place. Never export a run over the
confidential private baselines to a hosted service.

## Turning it on (two switches, both required)

```bash
pip install -e ".[observability]"          # the OTLP exporter
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318   # or ARES_OTLP_ENDPOINT (wins)
export ARES_ALLOW_TRACE_EXPORT=1           # explicit consent; any other value = off
```

- Setting only an endpoint exports nothing. `OTEL_EXPORTER_OTLP_ENDPOINT` is
  often set globally for other tools, and that alone must not ship ARES spans.
- With both set but the extra not installed, the run refuses with
  `TraceExportUnavailable` rather than silently not exporting.
- The protocol is OTLP over HTTP (protobuf). An endpoint without a path gets
  `/v1/traces` appended.
- Spans are flushed when each run's trace is written.

## Jaeger (local, nothing leaves the machine)

```bash
docker compose --profile observability up -d otel-collector jaeger
export OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318
export ARES_ALLOW_TRACE_EXPORT=1
ares eval blue ...                          # as usual
open http://127.0.0.1:16686                 # Jaeger UI, service "ares-blue"
docker compose --profile observability down
```

- The collector (`deploy/otel-collector.yaml`) listens on `127.0.0.1:4317`
  (gRPC) and `127.0.0.1:4318` (HTTP).
- It forwards to Jaeger over the compose network.
- Every port is bound to loopback.

## Langfuse (its OTLP endpoint)

Langfuse takes OTLP/HTTP at `<host>/api/public/otel`, with HTTP basic auth made
from the project's public and secret keys:

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=https://cloud.langfuse.com/api/public/otel   # or your self-hosted URL
export OTEL_EXPORTER_OTLP_HEADERS="Authorization=Basic $(printf '%s:%s' "$LANGFUSE_PUBLIC_KEY" "$LANGFUSE_SECRET_KEY" | base64)"
export ARES_ALLOW_TRACE_EXPORT=1
```

- The exporter reads the headers itself. ARES never reads, logs or stores them.
- Keep the keys in `.env` (gitignored), never in a committed file.
- A hosted Langfuse is off-machine. The table above lists what it will receive.
- A self-hosted Langfuse on loopback keeps everything local.

## Cost and latency in the report

This section does not depend on export. `summary.json` and `summary.md` always
include a **Cost and latency** block per arm and condition:

- p50/p95 wall time per run;
- p50/p95 model-call latency, from the span timings in the normalized traces;
- tokens;
- cost per run;
- cost per strict fix;
- the evaluation's spend against its `--max-spend-usd` cap.
