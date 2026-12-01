# Confirmatory run progress (evaluator-run session, 2026-12-01)

Private detail stays under `$PRIV`; no private case name, path or per-case row is written here. Blue never attacks;
the oracle is evaluator-side. No `excluded: true` flag is lifted: the 7 compose cases and the 2 XBEN cases are deferred,
not run, until the maintainer's authorization is recorded.

## Step 1: staged design pre-registered (before any run)
- User decisions of 2026-12-01: one repetition now, more later; shorten the wall time and parallelise as far as is safe;
  tier 2 = the existing "decent" reports (disclosed as detailed), and the one case without one uses its `report_mid.md`.
- `labs/blue/V2_PRECOMMIT.md` section 11 (staged execution), spec requirement "Staged confirmatory execution", design 10.7,
  tasks 9.11 to 9.16. Stage 1 = repetition 1; stage 2 = repetition 2, PRE-COMMITTED regardless of stage-1 results; tests
  only on complete data; any stage-1 summary is "interim, descriptive only". Deferred cases/expert/XBEN are later
  pre-declared stages under the identical protocol. Concurrency plan recorded (J = 2: all 6 authorised cases are .NET).
- The placeholder pin-block sentence the parser double-counted is reworded.
- `v2_confirm_analysis.py`: `--interim` (counts, cost, wall time, tamper, limit hits, every run; no test, no claim); the
  complete analysis refuses one repetition. Tests added.
- Private tooling: builder maps tier 2 to the decent reports (one case: `report_mid.md`), junior and mid manifests built
  (13 cases each, 7 excluded, scorable 6), launcher staged (`STAGE`, `JOBS`, `PIN_REF`, authorised cases only).
