---
id: ADR-0008
title: "Juice Shop: which version, which safety mode, which health check"
status: proposed
date: "2026-11-20"
deciders: [Dani]
area: [infra]
prs: [48]
issues: [34]
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0008 — Juice Shop: which version, which safety mode, which health check

## What PR #48 does (the option currently on the table)

`targets/juice-shop/docker-compose.yml`:

- image `bkimminich/juice-shop:${JUICE_SHOP_TAG:-v19.2.1}`
- published only on `127.0.0.1:3000` (not reachable from your network)
- `NODE_ENV=unsafe` "to enable the full set of challenges"
- no volume, so the database is recreated on every start
- a health check that runs `wget` inside the container, so `docker compose up --wait` blocks until ready

Plus a README with run/reset/pin-by-digest instructions.

## Decision points and options

### 1. Version pin

| Option | Pros | Cons |
|---|---|---|
| **v19.2.1 tag** (PR) | Exists on Docker Hub (checked 2026-11-20) | Not the latest; a tag can be re-pushed |
| **v20.4.0 tag** (latest release on Docker Hub, 2026-11-20) | Current | Untested by us; challenge set may differ |
| **Pin by digest** (`@sha256:…`) | Truly reproducible across machines | Must look up and update by hand |

### 2. Safety mode (`NODE_ENV=unsafe`)

Checked in the v19.2.1 source: `config/unsafe.yml` sets
`challenges.safetyMode: disabled`; the default is `auto`, which **turns off 17
dangerous challenges when running in Docker**: API-only XSS, Arbitrary File
Write, Blocked RCE DoS, CSP Bypass, Client-side XSS Protection, HTTP-Header XSS,
Local File Read, Memory Bomb, NoSQL DoS, NoSQL Exfiltration, Reflected XSS, SSTi,
Server-side XSS Protection, Successful RCE DoS, Video XSS, XXE Data Access, XXE DoS.

**Neither SSRF nor View Basket is on that list**, so `unsafe` adds nothing v1
needs, and it lets an autonomous agent trigger DoS / RCE-style challenges.

| Option | Pros | Cons |
|---|---|---|
| **Keep `NODE_ENV=unsafe`** (PR) | Every challenge available for later classes | Enables DoS/RCE challenges an agent could fire; conflicts with RoE §4 (no DoS) |
| **Default (`auto`)** | Safe in Docker; v1 challenges unaffected | Those 17 challenges unavailable (not needed for v1) |

### 3. Health check

Checked in the v19.2.1 `Dockerfile`: the runtime image is
`gcr.io/distroless/nodejs24-debian13`. Distroless images have **no shell and no
`wget`**, so the PR's health check cannot run. Expected result: the container is
reported unhealthy and `docker compose up --wait` fails. *Not yet confirmed by
running it (the image hasn't been pulled).*

| Option | Pros | Cons |
|---|---|---|
| **`wget` health check** (PR) | — | Almost certainly broken on this image |
| **Use the image's own Node** to fetch the version endpoint | Works inside distroless | Depends on the Node binary path inside the image (to verify) |
| **No container health check; ARES polls readiness from Python** through the guarded client | No image assumptions; reusable for labs | `--wait` no longer means "ready" |

### 4. Port binding `127.0.0.1:3000` (PR)

Alternative `0.0.0.0:3000` would expose a vulnerable app to your Wi-Fi network.
No reason to change; recorded for completeness.

## Evaluation criteria

1. Safety (RoE: no DoS, nothing exposed beyond the machine).
2. Reproducible runs.
3. Actually starts.

## Benchmark needed?

No benchmark, but a **run test**: `docker compose up --wait` with each
health-check option. Needs the image pulled (needs your OK to download).

## Current lean (not a decision)

Pin by digest of whichever version passes the run test; default safety mode;
readiness polled from Python.

## Decision

_Not decided._

## Links

- Components: [Juice Shop target](../components/juice-shop-target.md)
- Related decisions: [ADR-0007 target](0007-v1-practice-target.md), [ADR-0009 ground truth](0009-ground-truth-source.md)
- Sources: juice-shop/juice-shop @ v19.2.1 — `Dockerfile`, `config/unsafe.yml`, `config/default.yml`, `data/static/challenges.yml`
- PR: https://github.com/DaniSalman/ARES/pull/48
