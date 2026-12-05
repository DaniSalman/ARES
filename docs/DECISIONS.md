# ARES decision log

Every design decision, its status, and where it came from. How decisions are
made: [DECISION_PROCESS.md](DECISION_PROCESS.md). **Nothing marked `proposed` or
`evaluating` is settled, and the PRs that depend on it stay unmerged.**

## Open decisions

| ID | Decision point | Status | Comes from | Benchmark |
|---|---|---|---|---|
| [ADR-0006](decisions/0006-scope-granularity-host-vs-port.md) | Allow hosts, or host + port pairs | proposed (partly dissolved by ADR-0005) | `main` + PRs #47, #49 | [BENCH-002](benchmarks/BENCH-002-scope-escape-suite.md) planned |
| [ADR-0007](decisions/0007-v1-practice-target.md) | Which practice target(s) v1 runs against | proposed | PRs #48, #56 | small timing test (needs image pull) |
| [ADR-0008](decisions/0008-juice-shop-pin-and-runtime-config.md) | Juice Shop version, safety mode, health check | proposed | PR #48 | run test (needs image pull) |
| [ADR-0009](decisions/0009-ground-truth-source.md) | Ground truth for "found" and "fixed" | proposed | PR #48, #57 | oracle-agreement check (after #57) |
| [ADR-0010](decisions/0010-http-scope-enforcement-layer.md) | Where outbound HTTP scope is enforced | proposed (reframed by ADR-0005: container is primary) | PR #49 | [BENCH-002](benchmarks/BENCH-002-scope-escape-suite.md) planned |
| [ADR-0015](decisions/0015-intentest-fact-intent-dag.md) | Adopt Intentest's fact-intent DAG (intent→fact back edge, grounded-intent precondition, graph-in-loop digest); defer the 5-stage retrieval | proposed | [Intentest mapping](research/intentest-ares-mapping.md) + [deep-dive](research/literature/intentest-deep-dive.md) | end-to-end Kali run on a web target (planned, [strategy](research/benchmark-strategy.md)) |
| [ADR-0016](decisions/0016-artex-asset-graph-in-loop.md) | Wire ARTEX's asset graph + anchors + coverage into the live loop (parse-command extraction, discovered-only coverage, swallow errors) | proposed | [ARTEX catalog](research/artex-idea-catalog.md) §1.1/§1.3/§1.4 + [QA audit](research/artex-qa-audit.md) | recon-blind Juice Shop run on Kali populates assets/anchors/coverage (planned) |
| [ADR-0018](decisions/0018-contact-evidence-ladder.md) | Contact-evidence ladder: how the loop earns an anchor — a typed `http_request` tool records exchanges (reached), the confirmer verifies effects (effect-verified), tiers derived from the anchored node kind | proposed | [hybrid-readiness](research/ares-hybrid-readiness.html) §1 | recon-blind Kali run reports non-zero `reached` coverage (planned) |
| [ADR-0019](decisions/0019-independent-scoring-validation.md) | Independent scoring validation: carry response status so an inconclusive control (transport/`5xx`/`429`) never confirms (closes the recorded false positive); a frozen, model-free case suite grades verified / false-confirmation / held, read vs write apart (`ares score-check`) | proposed | [state audit](research/ares-current-state-audit.md) P0 #2 + [eval contract](research/ares-red-evaluation-and-demo.md) | frozen suite: 0 false confirmations; live View Basket + a 2nd objective on Kali (planned) |
| [ADR-0020](decisions/0020-reliable-red-evidence-handoff.md) | Reliable Red→confirmer evidence handoff: one shared evidence contract + resolver, canonical identity resolution with explicit failure, a preflight that gives precise feedback without touching the verdict, an enforced ownership prerequisite, bounded correction within budget, a durable in-context contract, associated evidence preservation, replay reasons from the deciding replay (confirmer stays independent; scope unchanged) | proposed | [BENCH-004](benchmarks/BENCH-004-independent-scoring-validation.md) §3 (autonomous run, 0 confirmed via unusable PoCs) | machinery: deterministic valid-handoff + invalid→corrected + two-mistake-repair regression, `ares score-check` 6/6 baseline; agent-quality: [BENCH-005](benchmarks/BENCH-005-red-evidence-handoff-autonomous-quality.md) (planned) |

## Settled decisions

| ID | Decision | Status |
|---|---|---|
| [ADR-0017](decisions/0017-live-red-graph-viewer.md) | Display a live dual graph from a local read-only snapshot | accepted 2026-11-29 (requesting maintainer) |
| [ADR-0014](decisions/0014-red-loop-substrate-sdk.md) | Red loop built on the OpenAI Agents SDK, keeping our own LiteLLM model seam (amends ADR-0001) | accepted 2026-11-22 (Dani) |
| [ADR-0013](decisions/0013-inherit-cai-ideas.md) | Inherit CAI's *ideas* (personas, tool roster + relationships) as cited reference, not its code/licence/CVE | accepted 2026-11-22 (Dani) |
| [ADR-0012](decisions/0012-red-execution-environment.md) | Red agent runs in one network-isolated Kali VM with Lab 001 inside (temporary; Docker/container later) | accepted 2026-11-22 (Dani) |
| [ADR-0011](decisions/0011-iterative-adversarial-loop.md) | ARES is an iterative adversarial hardening loop (multi-round), not a single find-fix-verify pass like Strix | accepted 2026-11-21 (Dani) |
| [ADR-0001](decisions/0001-red-agent-foundation.md) | Red agent = a custom ReAct loop over LiteLLM we own; Strix is the benchmark baseline, CAI is out | accepted 2026-11-21 (Dani) · supersedes PR #63 draft |
| [ADR-0005](decisions/0005-tool-execution-model.md) | Red agent's interface: full shell in a network-isolated container (reaches only the target) | accepted 2026-11-20 (Dani) |
| [ADR-0004](decisions/0004-decision-log-in-obsidian.md) | The decision vault lives in the ARES repo; the repo root is the Obsidian vault | accepted 2026-11-20 (Dani) |
| [ADR-0002](decisions/0002-github-not-jira.md) | Project management on GitHub, not Jira | accepted (pre-dates this process) |
| [ADR-0003](decisions/0003-one-time-github-setup.md) | One-time GitHub setup | accepted (pre-dates this process) |

## Decisions noticed but not yet written up

- How a decision record is added on each PR (Dani's flow: it rides with the OpenSpec spec), and its four open refinements — see the end of [ADR-0004](decisions/0004-decision-log-in-obsidian.md).

- Hostnames in the allowlist are matched exactly and never resolved through DNS ([Scope guard](components/scope-guard.md)).
- The structured PoC format and `replay()` contract between Red and Blue (#57, #50).
- Model choice for the Red agent and a judge from a different family (#59).
- The Red tool set exposed to the model (#60) and the trace format (#61).
- The tool container + no-egress network design, and reconstructing the replayable PoC from shell history — the sub-decisions ADR-0005 created.
- The eval baseline (#43): ADR-0011 commits to per-round TDSR/FDSR/SDR with Strix + a single-round ablation as baselines (folded into EVALUATION.md 2026-11-21).
- ARCHITECTURE.md, ITERATION_PLAN.md and EVALUATION.md were rewritten to the iterative loop (2026-11-21) per [ADR-0011](decisions/0011-iterative-adversarial-loop.md). The backlog/issues still describe the single pass — new work (round orchestrator, per-round metrics, escalation) is a consequence not yet filed.

## Map

- Components: [Scope guard](components/scope-guard.md) · [Tool runner](components/tool-runner.md) · [HTTP client](components/http-client.md) · [Juice Shop target](components/juice-shop-target.md) · [OWASP labs](components/owasp-labs.md) · [Red engine](components/red-engine.md) · [Findings schema](components/findings-schema.md) · [Blue agent](components/blue-agent.md) · [Eval harness](components/eval-harness.md)
- Benchmarks: [index](benchmarks/README.md) · [benchmark strategy (lab ladder)](research/benchmark-strategy.md) · [benchmark roadmap (v1→v2, CTF + RATESIS)](research/benchmark-roadmap.md)
- Reference / landscape: [Strix](reference/strix.md) · [CAI](reference/cai.md)
- Research / adopted ideas: [ARTEX QA audit](research/artex-qa-audit.md) · [new-capability gaps](research/new-capabilities-gap.md) · [Intentest deep-dive](research/literature/intentest-deep-dive.md) · [Intentest→ARES mapping](research/intentest-ares-mapping.md)
- Background: [ARCHITECTURE.md](ARCHITECTURE.md) · [EVALUATION.md](EVALUATION.md) · [RULES_OF_ENGAGEMENT.md](RULES_OF_ENGAGEMENT.md) · [ITERATION_PLAN.md](ITERATION_PLAN.md)
