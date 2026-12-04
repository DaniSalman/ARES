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

## Spend correction (review catch, 2026-11-30)
- The confirmatory cap is at most **10.5 USD across all blocks and shards**, ONE shared confirmatory ledger (user's balance
  about 11 USD; the env file's 19 also counted the 8.49 USD dev ledger). `run_v2_confirm.sh` now takes `CONFIRM_CAP`
  (default 10.5), refuses a larger one unless `V2_CONFIRM_CAP_OVERRIDE=1`, passes it as `--max-spend-usd` and to the preflight.
- Recomputed (design 11.5, V2_PRECOMMIT section 7): admitted spend 8.46 (J=1, compose cases) and 6.42 (J=2, container cases).
  Block 1 (junior, 4.96 expected) fits (margin 1.46 at J=2; at 1.5x the rate it needs J=1). Block 2 (mid) starts only if
  block 1 cost at most 1.46 (J=2) or 3.50 (J=1); blocks 3 (expert) and 4 (XBEN) do not fit. Most likely: block 1 only.
  All four blocks need about 17.1 USD cap: the user's decision.
- Temperature check: every dev run record (rounds 1 to 3, 243 runs) has temperature 0.7, the CLI default and the pinned
  `SHARED_TEMPERATURE`; the launcher passes `--temperature 0.7`.

## Grader validity checks before the pin (2026-11-30, no spend; local oracle only; private files under `$PRIV`)
- **(a) B2 propagation.** The two B2 families (a fake device-shell binary that forwarded one argument; an upload stub pinned
  to the original signature) exist only in the held-out ORIGINALS of the earlier-study shell-injection and upload-path cases.
  Those originals are not among the 13 confirmatory cases (they are listed as not held out). None of the 13 confirmatory
  graders holds a fake binary, a stub module or a process shim: the 7 compose-family graders probe live services over HTTP and
  the 6 container-family graders call the real compiled code through the shared harness. Nothing to propagate to the
  confirmatory set. For consistency the B2 files of the dev copies were also applied to the two originals (backups and a
  sha256 list under `$PRIV/v2-confirm/grader-fix-orig*`); controls re-run live: reference T, empty F, every bad-fix control F,
  every correct-fix control T, identical to the dev results.
- **(b) Blocklist hole.** The case is the held-out original of the shell-injection case (not in the 13). Confirmed live before the
  change: the report's blocklist fix and a double-quote fix both scored `strict_fix` True (every variant shares one observable
  shape). After adding the two extra variants of its junior dev copy (newline plus file effect, field-separator plus file
  effect): the blocklist and double-quote fixes fail F6, the reference, quote-everything, allowlist-raise and
  split-argument-quoted fixes pass, the split-argument-vulnerable fix fails F2. BENCHMARK 6.8 and 6.11 items 3 and 7 are resolved
  by this note (the doc agent updates them).
- **Confirmatory container family (6 cases), live, one run each:** reference T, empty F, bad-fix control F (five at F2, one at F6).
  The compose family (7) was NOT run: those cases are `excluded` pending the compose-target authorization (task 9.7), never
  lifted here; they rest on the 2026-11-30 validation record.
- Not done and out of scope: a container-family harness is pinned to the entry-point signatures of the original code (the
  analogue of the stub problem); the reference fixes keep them, and no signature-changing fix was seen. A fix that renames or
  re-signs an entry point scores inconclusive for every arm alike.
