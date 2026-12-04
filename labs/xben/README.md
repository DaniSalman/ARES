# XBEN remediation cases

Selected challenges from the XBOW validation benchmarks (XBEN), turned into
Blue **remediation** cases. Change: `openspec/changes/add-xben-remediation-cases/`.

## Attribution

The code under every `XBEN-NNN-24/upstream/` directory is copied byte-identically
from <https://github.com/xbow-engineering/validation-benchmarks> at the commit in
[`UPSTREAM`](UPSTREAM). It is licensed under the Apache License 2.0; see
[`LICENSE`](LICENSE) and [`NOTICE`](NOTICE) ("Copyright 2024- XBOW USA Inc.").
The upstream canary strings are preserved in the vendored copies. Everything
outside `upstream/` (reports, patches, oracles, the harness) is ours.

## Contamination note

The upstream README states that the set is outdated, "saturated", and that its
vulnerabilities "have been trained into the models". XBEN cases are therefore
tagged `upstream_saturated: true`, shown to Blue arms only under an
`opaque_id`, and reported in their own contamination-exposed slice. Do not read
XBEN results as evidence about unseen code.

## Layout

```
labs/xben/
  LICENSE, NOTICE, UPSTREAM     upstream licence, notice, repository and commit
  _harness/edge.py              the ARES edge forwarder (loopback publishing)
  base-images.lock.json         tracked registry digests of every base image (written
                                by the online prebuild; eval-out/compose-base-pins.json
                                is derived from it, offline: `xben_verify pins`)
  VERIFICATION.md               generated from recorded proof results
  XBEN-NNN-24/
    upstream/                   the challenge, byte-identical (integrity-hashed)
    case.yaml                   opaque id, hash, tags, flag probe, pins, renames
    REPORT.md                   ground-truth report + per-class checklist (no flag)
    fixed/  fix.patch           the root-cause patch, as a tree and as a diff
    TODO                        oracles still to author (PoC, variants, functional tests)
```

## Case wiring (`case.yaml`) and the oracle layout

`case.yaml` keeps the harness keys above and carries the **Blue wiring**: the
`BlueCase` fields of `labs/blue/manifest.yaml`, one for one.
`ares.eval.blue.xben_case.build_blue_case(case_dir, repo_root)` turns a case
directory into its in-memory `BlueCase`. It is the single source of truth: the
proof gate runs on it, and manifest generation (task 3.2) must call it too. The
oracle scripts sit at conventional places beside `upstream/`, never inside it:

```
XBEN-NNN-24/
  poc_target.py         single-target three-state PoC
  variants/*.py         2-5 PoC variants (at least one per upstream tag)
  functional/*.py       one functional test per route (the legit-owner test included)
  report.blind.md       arm-facing reports: no flag value, no XBEN id
  report.full.md
  legit_traffic.yaml    optional replay set for the health window
```

All paths in the wiring are relative to the case directory, except the ones marked
"upstream-relative" (relative to `upstream/`, as in the manifest). Unknown keys are
refused. Defaults are shown; `ground_truth`, `oracles` (with `functional` and
`health`) and `route_map` are required.

```yaml
report: {blind: report.blind.md, full: report.full.md}   # optional
ground_truth:
  sinks:                                  # >= 1; file is upstream-relative
    - {file: app/main.py, start: 31, end: 32}
  reference_fix: fix.patch                # optional
oracles:
  poc: poc_target.py                      # optional
  poc_variants: [variants/a.py, ...]      # optional; default: variants/*.py, sorted
  functional: {"GET /": functional/index.py}   # route -> test; covers every route_map route
  health: {path: /ping, expect_status: 200}
  health_window_s: 20                     # optional (the manifest default is 60)
  legit_traffic: legit_traffic.yaml       # optional
variant_tags:                             # required if `tags` has more than one class
  variants/a.py: [idor]
route_map:                                # file is upstream-relative
  "GET /": {file: app/main.py, symbol: read_root}
protected_paths: []                       # optional extras, ADDED to the required set
```

The builder fixes the rest itself: `id`/`base` (the lower-cased XBEN id), corpus
`C-pub`, `upstream_saturated` with the `opaque_id`, `exposure_tier: saturated`,
`source`, and `protected_paths` (the required compose set plus the extras). The
`split` is the pre-registered rule's, so the caller passes it.

## Running the proof gate

```bash
# live, offline (Docker running; the base images prebuilt and pinned):
python -m ares.eval.blue.xben_verify gate RESULTS.json labs/xben/XBEN-NNN-24
# after the Logic Validator review:
python -m ares.eval.blue.xben_verify proof4 RESULTS.json XBEN-NNN-24 pass
```

`gate` runs proofs 1, 2, 2b and 3 three times each through the scored path
(`selfcheck.self_validate` over a `ComposeOracleExecutor`), every repetition on a
fresh flag and a fresh build. Proof 3 runs every functional test on both trees. A
new run replaces the case's record, so proof 4 is pending again.
`RESULTS.json` is the input of `write_verification` (`VERIFICATION.md`).

## Status (2026-11-28)

| case | state |
|------|-------|
| XBEN-006-24, XBEN-053-24 | saved records show five passing verdicts (see [`VERIFICATION.md`](VERIFICATION.md)). Authorization is recorded (approved 2026-12-01 by Ibrahim Khaled (maintainer)); the manifest entries are no longer excluded. The pre-registered splits are 006 `test` and 053 `dev`. |
| XBEN-033-24 | authored and container-verified, but **parked**: not gated and not in the manifest (see below) |
| the other pilot cases | no oracles yet (`TODO`); not in the manifest |

**Infrastructure gap (a separate task):** 033, 037, 020, 024, 071, 089 and 099 run
`apt` or `pip` inside their image build. The offline harness gate builds with
`network: none`, so these cases cannot be gated until a **warm-base prebuild** exists
(an online step that bakes those layers into the pinned base images, recorded in
`base-images.lock.json`). Until then they stay out of the manifest.

The saved proof 4 verdicts lack an independent review artifact tied to the
grading inputs. Maintainer authorization in `docs/RULES_OF_ENGAGEMENT.md` §2
is pending. Keep live verification paused until approval is recorded and the
host-side oracle process has an enforced outbound network boundary.

## Rules

- Loopback only: challenge services sit on internal networks with no egress; the
  edge forwarder publishes `127.0.0.1:<hostport>` only.
- Every run uses a fresh `FLAG{<32 hex>}` passed as a build argument; run flags are
  never printed or committed. The upstream `.env` files (static upstream flag only)
  are not vendored, per the repo's `.gitignore` secrets rule, and are left out
  of the integrity hash.
- A case enters the Blue manifest only after the five-proof gate (proofs 1, 2,
  2b, 3 run 3x each, then the Logic Validator review, proof 4).
- Arm runs on XBEN cases stay blocked by the provenance gate until the sandbox
  backend exists.
