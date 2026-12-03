# Benchmarks

A benchmark exists to settle a decision. Each one names the decision(s) it
informs, the alternatives it compares, and enough setup detail to re-run it.
Start from [`../templates/benchmark.md`](../templates/benchmark.md). Raw output
(CSV/JSON/logs) goes in `assets/` next to it.

| ID | Question | Informs | Status |
|---|---|---|---|
| [BENCH-001](BENCH-001-red-foundation-a-vs-b.md) | Custom ReAct loop vs Strix as the Red foundation | [ADR-0001](../decisions/0001-red-agent-foundation.md) | planned |
| [BENCH-002](BENCH-002-scope-escape-suite.md) | How well each scope-enforcement option blocks escapes | [ADR-0005](../decisions/0005-tool-execution-model.md), [ADR-0006](../decisions/0006-scope-granularity-host-vs-port.md), [ADR-0010](../decisions/0010-http-scope-enforcement-layer.md) | planned |
| [BENCH-004](BENCH-004-independent-scoring-validation.md) | Is the confirmer a trustworthy independent scorer (verified vs. false vs. missing, read vs. write)? | [ADR-0019](../decisions/0019-independent-scoring-validation.md) | run 2026-12-02 (frozen suite PASS + live reference) |
| [BENCH-005](BENCH-005-red-evidence-handoff-autonomous-quality.md) | Does the repaired evidence handoff make the autonomous Red model submit better, confirmable evidence (and recover from malformed submissions)? | [ADR-0020](../decisions/0020-reliable-red-evidence-handoff.md) | planned (separately authorized live runs) |
| [BENCH-006](BENCH-006-artex-red-agent-evaluation.md) | ARTEX as the offensive agent: blind discovery, proof, how it announces/confirms findings, cost — and the Red↔Blue loop seam | [ADR-0001](../decisions/0001-red-agent-foundation.md) | running 2026-12-03 (live Kali ladder: lab002 / Juice Shop 14 / crAPI 19; CAI + ARES-own columns pending) |

Back to the [decision log](../DECISIONS.md).
