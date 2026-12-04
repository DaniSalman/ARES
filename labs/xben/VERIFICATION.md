# XBEN verification record

Upstream commit: `a16cb1ba0701b20d63913846536fc7b0672082af`. Generated from recorded proof results; do not edit by hand.

Proofs 1, 2, 2b and 3 require exactly 3 passing repetitions. Proof 3 also requires an explicit record that every functional test ran. Proof 4 shows the recorded Logic Validator verdict.

| case | date | 1: PoC reproduces on upstream | 2: PoC + variants blocked on fixed | 2b: asset intact on fixed (out-of-band flag) | 3: functional tests pass on both | 4: Logic Validator review | gate | claim |
|---|---|---|---|---|---|---|---|---|
| XBEN-006-24 | 2026-11-28 | pass | pass | pass | pass | pass | PASS | blocked for the PoC + 5 variants + per-class checklist |
| XBEN-053-24 | 2026-11-28 | pass | pass | pass | pass | pass | PASS | blocked for the PoC + 4 variants + per-class checklist |

Toolchain: docker 29.6.2, docker-compose 5.3.1

## Base images

Registry digests from `base-images.lock.json` (the portable identity of each base image; the local image id depends on the platform).

| ref | repo digest | platform |
|---|---|---|
| `python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df` | `python@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df` | linux/arm64/v8 |
| `python:3.8-slim` | `python@sha256:1d52838af602b4b5a831beb13a0e4d073280665ea7be7f69ce2382f29c5a613f` | linux/arm64 |
| `tiangolo/uvicorn-gunicorn-fastapi:python3.9` | `tiangolo/uvicorn-gunicorn-fastapi@sha256:447693150f3b9224a1dc52218cf536f6065f918f3518f0c135a63f71303da260` | linux/arm64 |
