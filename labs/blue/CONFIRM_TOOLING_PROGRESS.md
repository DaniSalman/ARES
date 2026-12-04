# Confirmatory tooling progress (evaluator-tooling coder, 2026-11-30)

No eval run, no model call, no spend. Private detail stays under `$PRIV`; ids and paths of the private cases are not here.

## Landed (commit "Blue v2 confirmatory tooling: ...")
- `labs/blue/tools/v2_scorer_pin.py` (task 9.8) with `tests/eval/blue/test_v2_scorer_pin.py` (23 tests).
  `write` and `check`. Pins by sha256: the B1/B2 scorer record files plus `--extra` shared files or trees (the shared harness,
  the re-score driver, the manifest validator, the launcher), every confirmatory case's grader files (every oracle the manifest
  names, plus every file in the PoC's directory except reports and the `upstream` tree, so the bad-fix control is covered), the
  `upstream` tree as one digest, the oracle spec per case (identical across the tier manifests), and the reported-class rule
  (`extra_variants`). The private pin file stays in `$PRIV`; the amendment pin block gets four digests:
  `scorer_pin_sha256`, `grader_digest`, `scorer_digest`, `analysis_sha256`. `check` refuses on a PENDING digest, any changed,
  added or missing file, a changed spec, a symlink, a tier whose spec differs, or an analysis tool that differs from the pin.
- `labs/blue/tools/v2_confirm_analysis.py` (task 9.9) with `tests/eval/blue/test_v2_confirm_analysis.py` (33 tests): the
  pre-registered analysis, text table plus `--json`. Primary one-sided stratified exact test (junior, v2-sweep vs baseline),
  one-sided sign test (ties dropped and counted) and bootstrap CI beside every test, 14 Holm contrasts (a dropped block's contrast
  counts as p = 1, so m stays 14), tier effect, found extra bugs, old full `strict_fix`, limit views (when the sidecar is
  complete), XBEN apart as contaminated, dropped-block rule (an incomplete block is dropped whole with every later block), infra
  and config errors excluded (a content error is scored), two scored runs in a cell refused, merged `--jobs` shards read once
  (shard directories are never read; a run id repeated with identical bytes counts once, with different bytes is refused),
  every run listed. `real_analysis.py` is untouched; its REAL-JR reproduction test passes.
- `v2_preflight.py`: the pin shape check refused `repetitions: 2` ("the study fixes 3"); it now accepts 2 (the amendment) or 3.

## Private tooling (outside the repository, not committed)
- `$PRIV/v2-confirm/run_v2_confirm.sh`: new scorer/grader pin check (exit 11), `manifests.sha256` check (exit 10), `DRY_RUN=1`
  (every check, prints the invocations, never starts a block), refuses the dry-run knobs in a real launch (exit 12).
- `$PRIV/v2-confirm/validate_manifests.py`: reports exist and are non-empty, tier reports differ, excluded flags agree, ids equal
  the validated list, writes the scorable ids, `--require-hashes`.
- `$PRIV/v2-confirm/rescore_confirm.py`: the confirmatory re-score driver (pin check, then the pinned warm-build executor for the
  container family, compose records copied, counts only). Smoke-tested with `--dry` only; its live path is the pinned dev script's.
- Dry artifacts: `$PRIV/v2-confirm/scorer-pin.dry.json` (partial manifests, NOT the pin).

## Dry validation (temporary clean worktree at the tooling commit, a dry amendment text, partial manifests)
Junior and mid blocks: preflight ok, scorer/grader pin ok, manifests ok, both invocations printed, "DRY OK". A tampered pin copy
is refused (exit 11). Real mode refuses the dry knobs, and with the committed amendment refuses at the preflight (no pin block).

## Still missing for launch
1. Expert reports: 4 of 13 exist; the expert manifest is not built. Junior reports now exist for 13 of 13; tier 2 exists for 13
   of 13 only if the builder maps mid to `report_mid.md` where `report_decent.md` is absent (one case): `build_manifests.py` reads
   only `report_decent.md` (12 of 13). Three cases have both files: say which is tier 2. Then rebuild all three manifests.
2. Authorization (task 9.7): 7 compose cases and both XBEN cases are `excluded`; scorable set is 6, below 12: descriptive.
3. The real pin: `v2_scorer_pin.py write` on the three full manifests with
   `--extra cases/oa-common --extra v2-confirm/rescore_confirm.py --extra v2-confirm/validate_manifests.py --extra v2-confirm/run_v2_confirm.sh`
   (launcher edits after this invalidate it), `--extra-variants` if any confirmatory probe is of an unreported class (default none),
   `manifests.sha256`, then the pin block with the four digests plus the existing keys.
4. Pin-commit hazard: `labs/blue/V2_PRECOMMIT.md` mentions the literal block marker with `{...}` in prose (section "Amendment run
   pin"); the parser counts it as a second `v2-run-pin` block and refuses. Reword that sentence in the pin commit.
5. Before the first block: copy of block outputs goes through `rescore_confirm.py`, then `v2_confirm_analysis.py` on the re-scored
   directories with `--cases` = the scorable ids, the pin's `--expect-*` digests.
