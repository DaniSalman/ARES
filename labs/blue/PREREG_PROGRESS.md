# Pre-registration progress (evaluator-setup session, 2026-11-30)

Freeze and pre-registration only: no eval run, no DeepSeek spend. Rules: private detail stays under `$PRIV`;
no tracked v2-surface file names the private or held-out paths; Blue never attacks; the other session's
(v2.1, `--jobs`) files are not touched.

## Step 1: freeze (done)
- `configs/blue/v2/frozen.json` written for the round-3 pin 505a63d; gate computed from the B1+B2 data: HELD.
  Details, pins and the byte-for-byte / behavioural-equivalence evidence: `labs/blue/V2_DEV_LOG.md`, "Freeze".
- OPEN ISSUE for the v2.1 coder: uncommitted edits in `src/ares/blue/prompts.py` (and `config.py`,
  `graph_query.py`, `v2_diag.py`) already change the `ares-blue-v2-sweep` system prompt hash in the shared
  working tree (`tests/blue/test_v2_frozen.py::test_the_repository_freeze_matches_the_working_tree` fails there).
  The committed tree at 18229c9 is equal to the freeze; the v2 path must stay hash-identical.
