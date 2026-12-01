# Benchmarks

A benchmark exists to settle a decision. Each one names the decision(s) it
informs, the alternatives it compares, and enough setup detail to re-run it.
Start from [`../templates/benchmark.md`](../templates/benchmark.md). Raw output
(CSV/JSON/logs) goes in `assets/` next to it.

| ID | Question | Informs | Status |
|---|---|---|---|
| [BENCH-001](BENCH-001-red-foundation-a-vs-b.md) | Custom ReAct loop vs Strix as the Red foundation | [ADR-0001](../decisions/0001-red-agent-foundation.md) | planned |
| [BENCH-002](BENCH-002-scope-escape-suite.md) | How well each scope-enforcement option blocks escapes | [ADR-0005](../decisions/0005-tool-execution-model.md), [ADR-0006](../decisions/0006-scope-granularity-host-vs-port.md), [ADR-0010](../decisions/0010-http-scope-enforcement-layer.md) | planned |

Back to the [decision log](../DECISIONS.md).
