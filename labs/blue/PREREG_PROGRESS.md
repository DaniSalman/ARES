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
