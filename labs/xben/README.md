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
  VERIFICATION.md               generated from recorded proof results
  XBEN-NNN-24/
    upstream/                   the challenge, byte-identical (integrity-hashed)
    case.yaml                   opaque id, hash, tags, flag probe, pins, renames
    REPORT.md                   ground-truth report + per-class checklist (no flag)
    fixed/  fix.patch           the root-cause patch, as a tree and as a diff
    TODO                        oracles still to author (PoC, variants, functional tests)
```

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
