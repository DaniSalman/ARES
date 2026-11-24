# AgentOps observability

## ADDED Requirements

### Requirement: Trace export is off unless the user opts in twice

The Blue tracer SHALL export spans to an OTLP endpoint only when an endpoint
is configured (`ARES_OTLP_ENDPOINT`, else `OTEL_EXPORTER_OTLP_ENDPOINT`) AND
`ARES_ALLOW_TRACE_EXPORT` is `1`. In every other configuration it SHALL attach
no exporter beyond its in-memory one.

#### Scenario: Default configuration exports nothing

- **WHEN** a `RunTracer` is built with neither variable set
- **THEN** its provider has only the in-memory processor and no span leaves
  the process

#### Scenario: Endpoint without consent exports nothing

- **WHEN** `OTEL_EXPORTER_OTLP_ENDPOINT` is set but `ARES_ALLOW_TRACE_EXPORT`
  is unset or not `1`
- **THEN** no exporter is attached

#### Scenario: Both set exports over OTLP/HTTP

- **WHEN** an endpoint is set and `ARES_ALLOW_TRACE_EXPORT=1`
- **THEN** finished spans are sent over OTLP/HTTP to the endpoint's
  `/v1/traces` path, and `shutdown()` flushes them

#### Scenario: Export requested without the extra

- **WHEN** export is enabled but the `[observability]` extra is not installed
- **THEN** building the tracer raises `TraceExportUnavailable` instead of
  silently not exporting

### Requirement: Cost and latency per condition

The evaluation report SHALL give, for each arm and condition, in both
`summary.json` and `summary.md`:

- p50 and p95 wall time per run;
- p50 and p95 model-call latency, taken from the span timings in the
  normalized traces;
- token totals (in, out, cached);
- total and per-run cost;
- cost per strict fix.

It SHALL also give the evaluation's spend so far against its cap.

#### Scenario: Synthetic records give exact percentiles

- **WHEN** the report summarizes synthetic records with known wall times,
  costs and trace durations
- **THEN** the p50/p95 values equal the linearly interpolated percentiles of
  those numbers

#### Scenario: Missing traces are counted, not invented

- **WHEN** some runs' traces cannot be found
- **THEN** latency is computed over the traces that exist, and
  `runs_with_trace` says how many there were

#### Scenario: Spend versus cap

- **WHEN** the evaluation ran with a cap and wrote a spend ledger
- **THEN** the report shows the ledger total, the cap, the remaining amount
  and the fraction used, or `n/a` when no cap was set
