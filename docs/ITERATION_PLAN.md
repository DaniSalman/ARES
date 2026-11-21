# ARES Iteration Plan

> Reflects [ADR-0011](decisions/0011-iterative-adversarial-loop.md): the single
> exploit→patch→re-test loop is the **MVP and baseline**; the **iterative
> multi-round** game is the contribution and gets its own iteration.

Goal: **get one round (find → patch → verified fix) working early, then build the
iterative multi-round hardening game on top and measure it.** A single round alone
is baseline-equivalent to Strix; the project's claim is the round orchestrator and
the across-round evaluation. Multi-*agent* splits are a separate, labeled stretch.

Organized into iterations, not calendar dates (adjust to course checkpoints). Each
iteration ends with something runnable.

---

## Iteration 0 — Foundations (infra + decisions)

**Outcome:** a working, governed environment the team and agents build in.

- Repo scaffolding, `AGENTS.md`, OpenSpec, CI, labels, templates, backlog, Project.
  *(done)*
- **Decide the Red-agent foundation** — custom loop vs. adopt Strix
  ([ADR-0001](decisions/0001-red-agent-foundation.md), [BENCH-001](benchmarks/BENCH-001-red-foundation-a-vs-b.md)).
  CAI is out ([reference/cai.md](reference/cai.md)).
- Stand up OWASP Juice Shop + the local labs in Docker; confirm `/api/Challenges`
  ground truth.
- Implement the **scope guard** first, and the **scope-isolated tool container**
  ([ADR-0005](decisions/0005-tool-execution-model.md)) — nothing touches a target
  before containment exists.

**Exit:** `pytest` green, scope guard rejects an out-of-scope host, container
reaches only the target, Juice Shop reachable, foundation decided.

## Iteration 1 — Red agent walking skeleton (IDOR first)

**Outcome:** the Red agent finds and *proves* one vuln class, once.

- `RedEngine` + the chosen implementation, running reason → `run_command` inside
  the container, with command + rationale logging.
- Start with **IDOR** (Juice Shop basket is difficulty 2 and shows in
  `/api/Challenges`; SSRF is difficulty 6 — do it later).
- Emit a schema-validated finding with a **replayable** PoC and a `confirmed`
  verdict backed by an executed PoC (observable side effect).
- Trajectory trace (JSONL) emitted.

**Exit:** `ares run-red` confirms the target IDOR with a replayable PoC, and the
trace shows the reasoning path.

## Iteration 2 — Blue agent + one closed round (the MVP)

**Outcome:** one full find → patch → verified-fix round, end to end.

- Blue ingests the trace, localizes the weak code/config, drafts a diff-level patch
  (PR against the target's working copy).
- Re-test: **replay** the PoC on the patched build; confirm closed **and** a
  service-health check shows no regression.
- `ares run-loop` runs one round: red → blue → re-test.

**Exit:** a single command demonstrates find → patch → verified-fixed on one vuln.
**This is the minimum viable demo — and, on its own, the single-pass baseline.**

## Iteration 3 — The iterative game (the contribution)

**Outcome:** the multi-round adversarial hardening loop runs.

- `src/ares/orchestrator/` runs **rounds**: round r attacks the system hardened by
  rounds < r; confirmed findings → Blue patches → re-test → round r+1.
- Stop condition: no new confirmed vuln for *k* rounds, or a max-round cap.
- Encourage the Red agent to **escalate** rather than replay the same exploit; the
  hardened system is the game's memory (agents stateless per round).
- `ares run-game` orchestrates the full multi-round loop.

**Exit:** `ares run-game` hardens a target across ≥ 2 rounds, each round's attack
and patch recorded, and the game terminates on the stop condition.

## Iteration 4 — Evaluation across rounds + rigor

**Outcome:** a defensible number, graded on trajectory, measured across rounds.

- Seeded-vuln set wired into `src/ares/eval/`; report the RvB metrics **per round**:
  **TDSR** (true fixes), **FDSR** (fake fixes), **SDR** (service disruption), plus
  attack-coverage/complexity growth. See [`EVALUATION.md`](EVALUATION.md).
- **Baselines:** Strix (single pass) and an ARES **single-round ablation**, to
  isolate what iteration adds.
- LLM-as-judge with **CoT-before-verdict**, judge from a different model family.
- External-validity slice (AutoPenBench / Cybench subtasks).
- Trajectory metrics (right answer for the right reason) from traces.

**Exit:** `ares eval` produces the across-round report + trajectory scores on the
seeded set and the external slice, with the baseline deltas.

## Iteration 5 — Harden, second exploit class, polish

- Add **SSRF** (out-of-band collector + payload-URL scope check).
- Error handling, flaky-run mitigation, trace/report polish for the demo.

## Stretch (v2) — Multi-agent split (labeled `v2-stretch`)

**Only after the v1 game is solid, and distinct from iteration.** Split the Red
loop into specialized agents (recon + exploitation-assessment) and/or a multi-stage
Blue pipeline. Framed explicitly as a stretch.

---

## Dependency order (what blocks what)

```
Iter 0 scope guard + container ──▶ Iter 1 Red ──▶ Iter 2 one round (MVP/baseline)
   ──▶ Iter 3 round orchestrator (THE CONTRIBUTION) ──▶ Iter 4 across-round eval
   ──▶ Iter 5 polish / SSRF ──▶ v2 multi-agent stretch
        ▲
ADR-0001 foundation + ADR-0005 container (land in Iter 0)
Juice Shop + labs target (land in Iter 0)
```

## Risk register (top risks, mitigations)

| Risk | Mitigation |
|------|-----------|
| "You built a worse Strix" (single pass is commoditized) | The contribution is the **multi-round** game + across-round measurement; single round is explicitly the baseline ([ADR-0011](decisions/0011-iterative-adversarial-loop.md)) |
| Red-agent foundation (CAI) is dead/vulnerable | CAI out; custom vs Strix via `RedEngine` seam + [BENCH-001](benchmarks/BENCH-001-red-foundation-a-vs-b.md) |
| Round orchestration / escalation eats time | One closed round (Iter 2) ships first and is demoable on its own; rounds are added on top |
| Multi-*agent* rabbit hole | v1 is one Red + one Blue; multi-agent is a labeled v2 stretch, separate from iteration |
| Vuln confirmation hand-wavy / hallucinated | `confirmed` requires an executed PoC + observable side effect, enforced in schema; re-test **replays** it |
| Agent wanders out of scope | structural allowlist + container network isolation, tested before any target work |
| Non-reproducible eval runs | Juice Shop DB resets on startup; pin the image; labs are deterministic |
