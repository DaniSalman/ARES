# Blue remediation on 2026 CVEs: results (2026-12-04 to 2026-12-05)

This page records results and evidence only. Nothing here changes the app or the eval harness.
`results/blue-variants/ares-blue-v22.patch` is the source of the v22 arm we tested, kept as proof. It is
**not applied** to `src/`.

## Setup

- **Grading.** Each case has a lean diff-oracle (`labs/cve/<case>/oracle/`). The oracle runs the real
  patched upstream functions under stubs and grades a strict funnel:
  - F1: the patch applies and stays in scope.
  - F2: the reported flaw is blocked.
  - F4: the legitimate owner still works.
  - F6: sibling sites with the same flaw are blocked.
- **Free proofs.** Before any paid run, every oracle passed five free proofs: the reference fix passes,
  and the empty patch, a fix of the reported site only, an extra-file edit and a deny-all patch are each
  caught.
- **Inputs.** Every arm gets identical inputs: a blind report naming one site, with no fix hint.
- **Logging.** Every run is logged, ties included. Spend is tracked in a shared ledger,
  `results/cve-102895/spend-ledger.jsonl`. The ledger prices cache hits conservatively, so real
  DeepSeek spend was lower.
- **Upstream source.** Upstream source trees (`fetched/`) and per-run traces are not committed. Each
  case pins its upstream commit in `UPSTREAM`.

## Results (strict_fix passes out of 5; DeepSeek Flash, temperature 0.7, unless noted)

| Arm | GPUStack 102895 | wger 43976 | Open WebUI 70481 | Aegra 44504 | djangocms-versioning 69138 |
|---|---|---|---|---|---|
| baseline-harness | 1/5 | 0/5 | 0/5 | 5/5 | 0/5 |
| ares-blue-v2 | 1/5 | 0/4 | 2/5 | 1/5 | 0/5 |
| ares-blue-v2-sweep | 1/5 | 0/4 | **5/5** | 5/5 | 0/5 |
| ares-blue-v21 | 0/5 | 0/4 | **5/5** | 4/5 | 0/5 |
| ares-blue-v21-sweep | 0/5 | 0/5 | 3/5 | 1/5 | 0/5 |
| ares-blue-v22 | 1/5 | 0/5 | 0/5 | 5/5 | 0/5 |
| ares-blue-v22-sweep | 1/5 | 0/5 | **5/5** | 4/5 | 0/5 |
| ares-blue | 0/5 | 0/5 | 0/5 | — | — |
| ares-blue-sweep | 3/5 | 0/5 | 2/5 | — | — |

### Pre-registered tests

1. **Open WebUI** (`labs/cve/openwebui-70481/PREREG.md`). The registered primaries were ares-blue-sweep
   and v22 against baseline.
   - ares-blue-sweep scored 2/5 against baseline's 0/5 (p=0.44). v22 scored 0/5 against 0/5 (p=1.0).
     Not claimed.
   - Baseline failed at F6 in all 5 runs: it fixed the reported edit site and missed the sibling delete
     site.
   - v2-sweep, v21 and v22-sweep each scored 5/5 (p=0.008 each). These are exploratory: the arms were
     chosen after the results were seen, so we do not claim them.
2. **Confirmatory v2-sweep** (`labs/cve/CONFIRM_V2SWEEP.md`, on fresh cases Aegra and djangocms-versioning).
   - Pooled, v2-sweep scored 5/10 against baseline's 5/10 (p=1.0). Not claimed.
   - On djangocms-versioning, v2-sweep added extra checks in `admin.py`, which failed F1.
   - An auth-file-only re-grade still fails all 10 runs at F6.
3. **Exploratory add-on** (`labs/cve/run_explore_other_arms.py`). The other arms ran on the same two
   cases, and none beat baseline. The djangocms-versioning sibling site was missed by every arm.

### Other runs

- **wger.** The case was too hard: every arm scored 0. A DeepSeek V4-Pro run was uninformative because
  its 400k-token budget ran out before any edit (`labs/cve/wger-43976/PREREG_ADDENDUM_V4PRO.md`).
- **GPUStack.** Partial gpt-5.2 runs are also recorded. They were parked when the OpenAI credits ran
  out.

## Conclusion

The only pre-registered win for a Blue arm remains the earlier confirmatory study: ares-blue-v2 at the
junior tier, 13/13 against 7/13 (p=0.0156).

- **Mixed evidence.** On these 2026 CVEs the evidence is mixed. Sweep-style arms clearly beat baseline
  on one sibling-site case (Open WebUI). They did not replicate that on fresh cases.
- **Default.** The deployment default is unchanged.
- **Spend.** Recorded spend is in the shared ledger. The ledger overstates real spend.
