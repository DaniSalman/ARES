# Benchmark document progress (docs writer, 2026-11-30)

Task: draft `docs/blue/BENCHMARK.md` (what the Blue benchmark measures, how its cases were built, why it is
fair and hard, threats to validity, result placeholders). Docs only: no code read-write, no eval run, no spend.
Rules kept: no oa or ClassMate source, snippets, file names, routes or held-out case ids; no held-out id patterns;
the three restricted path prefixes are not written; README.md, src/, openspec/, the manifests and the other
session's files are not touched.

## Sources read

`labs/blue/V2_DEV_LOG.md` (all), `V2_PROGRESS.md`, `V2_QA_NOTES.md`, `V21_PROGRESS.md`, `REAL_PROGRESS.md`,
`REAL_PRECOMMIT.md` (sections 1 to 7), `PREREG_PROGRESS.md`, `GAP_REPORT.md` (summary), `VERIFICATION.md` (public
tables), `heldout_cases.yaml` and `exposed_cases.yaml` (registers: ids and flags only, no case content),
`docs/EVALUATION.md` section 7, `docs/ARCHITECTURE.md`, the v2 proposal, design 10 and study spec, and the funnel,
oracle, tamper, self-check and run-order code under `src/ares/eval/blue/`. Public HTB report files were read as
the concrete example. No held-out case directory was opened.

## Status

- Draft written: all seven sections plus a status block, open items and an appendix of dev reference numbers.
- Results are placeholders marked `[PENDING]`.
- Not committed here: this note (the instruction commits the document only).

## Items the study owner must settle (also listed in the document)

1. Repetitions: the brief says 2, the OpenSpec design and the dev rounds use 3.
2. The tier-to-instrument mapping (T1 to T3 against the existing junior, blind, medium and full reports).
3. The pre-registration amendment does not exist yet; the document describes what it must contain.
4. Whether the confirmatory graders that share a family with the two dev graders fixed in B2 get the same fix.
5. Timing statement: the arm quantities were frozen at pin 505a63d (before round 3 ran); the commit that
   records the freeze came after the evaluator incident note.
