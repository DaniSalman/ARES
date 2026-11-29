# Blue v2 progress (openspec change `add-blue-v2-budget-efficiency`)

Resume note for the implementing agent (updated per task group). No model runs, no pushes,
no tags. Held-out rule: never read `labs/xben/**`, fresh HTB or private cases, or anything
`labs/blue/heldout_cases.yaml` names.

Environment: `.venv/bin/python -m pytest ...`, `.venv/bin/ruff check .`,
`openspec validate --all --strict`. Baseline before this change: `tests/blue` 536 passed;
`ruff check .` has errors only in the other session's untracked `jr.py`.

## Done

- 0.1 pins: `configs/blue/v2/frozen-pins.json`, `tests/blue/test_frozen_pins.py`.
- 0.2 toolchain measurement: `labs/blue/tools/measure_toolchain.py`,
  `tests/eval/blue/test_measure_toolchain.py`, record `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`
  (live run in the dotnet8 sandbox, `--network none`, synthetic fixtures, no model).
  Findings: `dotnet` restore, build and test all fail in 0.12 to 0.24 s with an identical
  prefix (IOException on `NuGet-Migrations`: the read-only sandbox home); `mvn`, `gradle`,
  `go`, `cargo`, `make` are absent (exit 127, about 0.05 s); `pytest` and `npm` also succeed
  and their fast failures depend on the code. Decision: the guard's family list is
  `dotnet msbuild mvn gradle go cargo make`; `pytest tox npm pnpm yarn` are NOT in it (an
  edit can change their failures, so the family rule would be a false positive: spec
  deviation, see below). `fast_fail_s` measured max 0.24 s (recommended 0.5), kept at the
  design's 1.0; `family_threshold` 2.
- 0.3 held-out register: `labs/blue/heldout_cases.yaml` (DEFAULT, `confirmed: false`),
  `tests/blue/test_heldout_isolation.py`.

## Next

1.x scaffolding, then 2.x guard, 3.x graph and locating tools, 4.x delivery and recorder,
5.x arms, 6.x evaluation plumbing.

## Blockers and open items for the user

- 0.3: the user has not yet confirmed the held-out register (default applies).
- 0.4 (private): fresh-case supply count is the user's to report.
- Tasks 7.x, 8.1, 9.x, 10.x, 11.1 need scored or LLM runs, a held gate or the fresh cases:
  not started.

## Spec deviations (so far)

- Guard family list trimmed to environment-bound toolchains by the 0.2 measurement (design
  §4.3 lists `npm pnpm yarn pytest tox` too; open question 3 and task 0.2 allow the list to
  change from the measurement).
