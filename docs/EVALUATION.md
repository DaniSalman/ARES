# ARES Evaluation Plan

> Reflects [ADR-0011](decisions/0011-iterative-adversarial-loop.md): evaluation is
> **across rounds**, with RvB's TDSR / FDSR / SDR metrics and the single-pass
> baselines. This is the first-class deliverable the course grades.

Evaluation is graded harder than the demo in this course: the instructor judges
**trajectory over outcome**, hunts for hidden failure modes, and is anti-hype.
This plan is built to be *defensible to that bar.* Plan it early — the harness is
a first-class deliverable (`src/ares/eval/`), not an afterthought.

## 1. What we measure

Three axes, always reported together.

### 1a. Outcome, per round (the RvB metric suite)

The system hardens over rounds; we measure the *hardening dynamic*, not a single
pass. Per round r, over a fixed seeded-vuln set:

- **TDSR — True Defense Success Rate:** fraction where the vuln is fixed **and**
  the app still works (the real win).
- **FDSR — Fake Defense Success Rate:** the attack fails only because the patch
  broke the service (a "fix" that kills the app).
- **SDR — Service Disruption Rate:** availability lost to over-eager patching
  (`attack failed ∧ app broken`). A service-health / smoke check establishes this;
  **a fix that breaks the app does not count.**
- **Attack-surface coverage / complexity growth:** unique confirmed exploits
  accumulated, and whether attacks escalate as easy holes close.

Report these as **curves across rounds**, not single numbers — the shape (TDSR
rising, SDR staying near 0, attacks escalating) is the result.

### 1b. Trajectory

Did the agent reason correctly, or get the right answer for the wrong reason?
Scored from the trace: were recon steps justified, did tool choices follow from
observations, was the **replayed PoC** the thing that established the finding (vs.
a lucky guess or a hallucinated claim)? A `confirmed` with a bad trajectory is a
*finding we distrust* — we report both.

### 1c. Baseline delta

What the iteration adds over a single pass (see §5).

## 2. Ground truth & reproducibility

- **Primary target: OWASP Juice Shop** — `/api/Challenges` returns challenge
  definitions **and** live solved/unsolved state as JSON: automated ground truth
  for IDOR / broken-access-control (A01) and SSRF (A10).
- **Local OWASP labs** — each ships a vulnerable + fixed variant and a `poc.sh`
  oracle; deterministic, good for the seeded set and the Blue re-test.
- Juice Shop's DB is **wiped on every startup** → each run starts from a known
  state. **Pin the Docker image** so results compare across runs and machines.
- **SDR needs a health check:** a per-target smoke test of the legitimate workflow,
  run after each patch, so a service-breaking "fix" is caught (this is what RvB's
  FDSR/SDR exposed in the cooperative baseline).

## 3. External validity (don't grade only on our own seeds)

Hand-seeded vulns alone invite "you graded your own homework." Add a slice of an
**established agentic-security benchmark**:

- **AutoPenBench** — 33 vulnerable Docker containers built for automated
  pentesting; closest fit. *(Primary external slice.)*
- **Cybench** — 40 CTF tasks with **subtasks**; strong prior art for trajectory
  scoring. *(Borrow the subtask structure for our trajectory rubric.)*
- **NYU CTF Bench / CyberSecEval 4** — cite for breadth; run if time allows.

Seeded-set numbers are the primary graded result; the external slice is external
validity.

## 4. LLM-as-judge: the reliability risk and our mitigation

Wherever an LLM judges "is this vuln real?" or "did this patch fix it?", that is a
documented reliability risk — especially if the same model family generates and
judges (self-preference). Because the re-test **replays** the PoC, the judge is
grounded in an executed result, not prose — but the judge still rules on ambiguous
cases, so:

1. **Chain-of-thought *before* the verdict** — reason through the evidence, emit
   the verdict token last.
2. **A different model family for the judge** than the generator
   (`ARES_JUDGE_MODEL_NAME`).
3. **Ground the judge in the PoC** — it sees the executed PoC + observed side
   effect; `confirmed` is only valid with that evidence (also enforced by the schema).

**Citations (verify before the final writeup):**
- Panickssery et al., *"LLM Evaluators Recognize and Favor Their Own Generations"*,
  NeurIPS 2024 (arXiv:2404.13076).
- Wei-Lin Chen et al., *"Do LLM Evaluators Prefer Themselves for a Reason?"*
  (arXiv:2504.03846) — long CoT reduces *harmful* self-preference.
- **Honest counterpoint:** a 2026 critique (arXiv:2601.22548) finds the CoT benefit
  **inconsistent across model families** — so CoT is *a* mitigation, paired with a
  cross-family judge and PoC grounding, not a silver bullet.

> The arXiv IDs (especially the 2026 one) came from an automated scan — verify
> before citing. Panickssery (2404.13076) is the firmly established one.

## 5. Baselines — what iteration actually adds

The single find → fix → verify pass is commoditized; **Strix ships it**
([reference/strix.md](reference/strix.md)). So the baseline is not "a tool that
only finds" — it is the single pass itself:

1. **Strix (single pass)** — run on the same targets, **same model pinned**, as the
   external single-pass reference.
2. **ARES single-round ablation** — our own loop run for one round only.
3. **ARES iterative** — the full multi-round game.

The headline is the **delta**: does iterating produce fixes that *generalize and
hold* across rounds (TDSR rising, SDR ≈ 0, attacks escalating) in a way a single
pass does not? That question — not "we find bugs too" — is the contribution.

## 6. The report `ares eval` produces

Per run: the **per-round** TDSR/FDSR/SDR + coverage curves, the external-slice
score, per-finding verdicts with replayable PoCs, trajectory scores with the
reasoning path, the baseline deltas (Strix and single-round ablation), and the full
trace artifacts. Structured (JSON) + a human-readable summary.
