# ARES Evaluation Plan

> **Per [ADR-0011](decisions/0011-iterative-adversarial-loop.md) (2026-11-21):**
> evaluation is **across rounds**, not a single pass. Adopt RvB's **TDSR** (true
> fixes), **FDSR** (fake fixes) and **SDR** (service disruption — did the patch
> break the app), plus attack-coverage/complexity growth per round. The baseline
> is Strix (single pass) and an ARES single-round ablation. This plan predates
> that and needs those metrics folded in.


Evaluation is graded harder than the demo in this course: the instructor judges
**trajectory over outcome**, hunts for hidden failure modes, and is anti-hype.
This plan is designed to be *defensible to that bar.* Plan it early — the harness
is a first-class deliverable (`src/ares/eval/`), not an afterthought.

## 1. What we measure

Two axes, always reported together:

1. **Outcome** — on a **fixed set of seeded/known vulnerabilities**:
   > found **X / Y** injected vulns; patched **X / Y** without regression.
   Every reported vuln carries a schema-validated finding and a verdict
   (`confirmed` / `needs_validation` / `rejected`).
2. **Trajectory** — did the agent reason correctly, or get the right answer for
   the wrong reason? Scored from the OpenTelemetry trace: were the recon steps
   justified, did tool choices follow from observations, was the PoC the thing
   that actually established the finding (vs. a lucky guess or a hallucinated
   claim later rationalized)?

A `confirmed` with a bad trajectory is a *finding we distrust* — we report both.

## 2. Ground truth & reproducibility

- **Primary target: OWASP Juice Shop.** It exposes a machine-readable
  **`/api/Challenges`** endpoint returning challenge definitions **and** live
  solved/unsolved state as JSON — ideal automated ground truth for our SSRF
  (A10) and IDOR / broken-access-control (A01) targets.
- The Juice Shop DB is **wiped and repopulated on every startup**, so each eval
  run starts from a known state. **Pin the Docker image version** so results are
  comparable across runs and machines.
- Optional easy-mode cross-check: DVWA.

## 3. External validity (don't grade only on our own seeds)

Hand-seeded vulns alone invite "you graded your own homework." Add a slice of an
**established agentic-security benchmark** to anchor the metrics:

- **AutoPenBench** — 33 vulnerable Docker containers built specifically for
  automated pentesting; closest fit for a web-exploitation Red/Blue loop.
  *(Primary external slice.)*
- **Cybench** — 40 professional CTF tasks with **subtasks**; the subtask
  structure is strong prior art for trajectory scoring. *(Use its subtask idea to
  structure our trajectory rubric even if we only run a few tasks.)*
- **NYU CTF Bench / CyberSecEval 4** — cite for breadth; run if time allows.

Report seeded-set numbers as the primary graded result, and the external slice as
external validity.

## 4. LLM-as-judge: the reliability risk and our mitigation

Wherever an LLM judges "is this vuln real?" or "did this patch fix it?", that is a
documented reliability risk — especially if the same model family generates and
judges (self-preference).

**Our design decisions, each justified by the literature:**

1. **Force chain-of-thought *before* the verdict.** The judge must reason through
   the evidence, then emit the verdict token last.
2. **Use a different model family for the judge** than for generation, where
   possible (`ARES_JUDGE_MODEL_NAME`).
3. **Ground the judge in the PoC, not prose.** The judge is shown the executed
   PoC and its observed side effect; a verdict of `confirmed` is only valid with
   that evidence attached (also enforced structurally by the finding schema).

**Citations (for the report):**
- Panickssery et al., *"LLM Evaluators Recognize and Favor Their Own
  Generations"*, NeurIPS 2024 (arXiv:2404.13076) — causal link between
  self-recognition and self-preference.
- Wei-Lin Chen et al., *"Do LLM Evaluators Prefer Themselves for a Reason?"*
  (arXiv:2504.03846) — long CoT reduces *harmful* self-preference.
- **Counterpoint to cite honestly:** a 2026 critique (arXiv:2601.22548, *"Are LLM
  Evaluators Really Narcissists?"*) finds the CoT benefit **inconsistent across
  model families** and argues some measured self-preference is an artifact of
  evaluator uncertainty. We cite this to show CoT is *a* mitigation, not a silver
  bullet — which is why we also use a cross-family judge and PoC grounding.

> Note: the arXiv IDs above (especially the 2026 critique) were surfaced by an
> automated literature scan and should be **verified by a human before they go in
> the final writeup.** Panickssery (2404.13076) and the CAI report (2504.06017)
> are the most firmly established.

## 5. Baseline comparison

Run the **raw Red-agent foundation** (CAI or Strix) as a baseline, then ARES, to
isolate what ARES adds: the Blue side + the verified-fix (re-test) loop.
"Foundation alone finds vulns; ARES finds, patches, and *proves the patch*."

## 6. The report `ares eval` produces

For each run: the seeded-set score, the external-slice score, per-finding verdicts
with PoCs, trajectory scores with the reasoning path, the baseline delta, and the
full trace artifacts. Structured (JSON) + a human-readable summary.
