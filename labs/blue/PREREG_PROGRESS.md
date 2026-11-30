# Pre-registration progress (evaluator-setup session, 2026-11-30)

Freeze and pre-registration only: no eval run, no DeepSeek spend. Rules: private detail stays under `$PRIV`;
no tracked v2-surface file names the private or held-out paths; Blue never attacks; the other session's
(v2.1, `--jobs`) files are not touched.

## Step 1: freeze (done)
- `configs/blue/v2/frozen.json` written for the round-3 pin 505a63d; gate computed from the B1+B2 data: HELD.
  Details, pins and the byte-for-byte / behavioural-equivalence evidence: `labs/blue/V2_DEV_LOG.md`, "Freeze".
- Correction the same day (before any launch): the freeze tool's sweep prompt hash depended on the process
  environment (the allowlist line in the system prompt); fixed in `v2_freeze.py`, `frozen.json` re-written, see the dev log.
  The v2.1 coder's uncommitted edits do not change either frozen prompt (checked).

## Step 2: pre-registration amendment (committed; pin NOT yet written)
- Spec requirement "Confirmatory design (amendment of 2026-11-30)", design 10.6 and 11.5, tasks 9.3 to 9.10, and
  `labs/blue/V2_PRECOMMIT.md` (the amendment). `openspec validate --all` clean.
- Coordinator's second decision folded in: three report tiers (junior, mid, expert), blocks junior, mid, expert,
  XBEN (junior only), dropped whole if spend runs out, primary unchanged (junior), tier contrasts secondary
  (Holm over 14), descriptive tier-effect table. Tier-3 reports are another agent's: placeholder + check task 9.6.
- Private tooling in `$PRIV/v2-confirm/`: `build_manifests.py`, `validate_manifests.py`, `run_v2_confirm.sh`,
  `scorer-code.sha256`, `validated-ids.txt`. Manifests `$PRIV/manifest-v2-confirm-{junior,mid,expert}.yaml`
  are built only when every report exists (junior and mid: 12 of 13, expert: 0 of 13); the partial builds load
  with the project's loader (12 cases, 7 carry `excluded: true`).
- BLOCKERS for the pin (see V2_PRECOMMIT section 9): (1) one confirmatory case has no junior and no mid report;
  (2) no expert report yet; (3) 7 of 13 confirmatory cases and both XBEN cases are `excluded` in their manifests
  pending the maintainer's compose-target authorization (never lifted here); (4) scorer grader pin for the
  confirmatory cases; (5) analysis tool (one-sided test, tiers, Holm 14) not yet built; (6) `--jobs` landed in 1800499 (that commit also swept in this amendment's
  first staged version: the amendment text first appears in 1800499, final in the next commit); it is not for compose
  cases, so a tier block is two invocations (compose family with 1 job, container family with J jobs, pinned).
