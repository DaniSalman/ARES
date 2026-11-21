# ARES Iteration Plan

> **Per [ADR-0011](decisions/0011-iterative-adversarial-loop.md) (2026-11-21):**
> the single "exploit→patch→re-test" loop below is the **MVP stepping stone and
> the baseline**, not the contribution. ARES's contribution is the **iterative
> multi-round** adversarial hardening game (RvB); a round orchestrator belongs
> after the single-loop MVP. This plan needs that milestone added.


Goal: **a working, demoable one-Red/one-Blue exploit→patch→re-test loop early**,
then harden and evaluate it. Ambition (multi-agent) is an explicit, labeled
stretch — presented as a deliberate tradeoff, not a failure to finish.

The plan is organized into iterations rather than hard calendar dates (adjust to
the course checkpoints). Each iteration ends with something runnable.

---

## Iteration 0 — Foundations (infra + decisions)

**Outcome:** the repo is a working, governed environment the team and agents can
build in.

- Repo scaffolding, `AGENTS.md`, OpenSpec initialized, CI, labels, issue/PR
  templates, backlog seeded into GitHub, org Project set up. *(this setup)*
- **Ratify the Red-agent foundation** (ADR 0001) — the one blocking decision.
- Stand up OWASP Juice Shop locally in Docker; confirm `/api/Challenges` gives
  machine-readable ground truth.
- Implement the **scope guard** (`src/ares/scope/`) + its tests first — nothing
  touches a target before this exists.

**Exit criteria:** `pytest` green, scope guard rejects an out-of-scope host in a
test, Juice Shop reachable locally, foundation decided.

## Iteration 1 — Red agent walking skeleton (SSRF **or** IDOR)

**Outcome:** the Red agent finds and *proves* one vuln class on Juice Shop.

- `RedEngine` + the chosen implementation, running the recon→interpret→next-tool
  loop through the scope-guarded tool runner.
- Wire 1–2 tools (nmap + an HTTP probe; add a fuzzer only if needed).
- Emit a schema-validated **finding** with a reproduction vector and a
  `confirmed` verdict backed by an **executed PoC** (observable side effect).
- Trajectory trace emitted (OpenTelemetry).

**Exit criteria:** `ares run-red` confirms the target SSRF/IDOR with a reproducible
PoC, and the trace shows the reasoning path.

## Iteration 2 — Blue agent + closing the loop

**Outcome:** the full exploit→patch→re-test loop runs end to end on one vuln.

- Blue ingests the trace, localizes the weak code/config, drafts a diff-level
  patch (opened as a PR against the target's working copy).
- Verification: Red re-runs the PoC against the patched build; confirms closed +
  no obvious regression.
- `ares run-loop` orchestrates red → blue → re-test.

**Exit criteria:** a single command demonstrates find → patch → verified-fixed on
one seeded vuln. **This is the minimum viable demo.**

## Iteration 3 — Evaluation harness + rigor

**Outcome:** results are a defensible number, graded on trajectory.

- Seeded-vuln set wired into `src/ares/eval/`; report "found X/Y, patched X/Y
  without regression."
- LLM-as-judge with **CoT-before-verdict**; judge uses a different model family.
- Add an external-validity slice (AutoPenBench or Cybench subtasks) — see
  [`EVALUATION.md`](EVALUATION.md).
- Trajectory metrics (right answer for the right reason) reported from traces.

**Exit criteria:** `ares eval` produces the report + trajectory scores on the
seeded set and the external slice.

## Iteration 4 — Harden, second exploit class, polish

**Outcome:** robustness and a second class if time allows.

- Add the second exploit class (IDOR if SSRF was first, or vice versa).
- Error handling, flaky-run mitigation, trace/report polish for the demo.
- Baseline comparison: raw foundation (CAI/Strix) vs. ARES, to show what the
  Blue side + verified-fix loop adds.

## Stretch (v2) — Multi-agent split (labeled `v2-stretch`)

**Only after the v1 loop is solid.** Split the Red loop into specialized agents
(recon/discovery + exploitation-assessment) and/or a multi-agent Blue pipeline.
Framed explicitly as a stretch to show the working-demo-vs-ambition tradeoff.

---

## Dependency order (what blocks what)

```
Iter 0 scope guard ──▶ Iter 1 Red ──▶ Iter 2 Blue/loop ──▶ Iter 3 eval ──▶ Iter 4 polish ──▶ v2 stretch
        ▲
ADR 0001 foundation (must land in Iter 0)
Juice Shop target (must land in Iter 0)
```

## Risk register (top risks, mitigations)

| Risk | Mitigation |
|------|-----------|
| Red-agent foundation (CAI) is dead/vulnerable | ADR 0001 + `RedEngine` seam; decide early in Iter 0 |
| Multi-agent rabbit hole eats the semester | v1 is single-loop by design; multi-agent is labeled stretch |
| Vuln confirmation is hand-wavy / hallucinated | "confirmed" requires executed PoC + observable side effect, enforced in schema |
| LLM-judge self-preference | CoT-before-verdict + different judge model family + critique cited |
| Agent wanders out of scope | structural allowlist guard, tested before any target work |
| Non-reproducible eval runs | Juice Shop DB resets on startup; pin the image version |
