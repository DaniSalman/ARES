# Blue corpus: live verification record

Everything here was run locally against loopback-only targets (127.0.0.1 inside
`--network none` containers, see `docs/RULES_OF_ENGAGEMENT.md`), through
`GuardedRunner` -> `ScopeGuard`. Benign PoCs only. No model was called.

## 1. Sandbox backend (eval tasks 3.8, 3.9), 2026-11-24

Host: macOS (Darwin 25.6), Docker Desktop, docker client/server 29.6.2, linux/arm64.

| Item | Value |
|---|---|
| Image | `ares-blue-sandbox:py3.12-node24` (`labs/blue/sandbox/Dockerfile`) |
| Local image id | `sha256:f16fc76a6abffeac8e47716fee322ef974e930cff5ef83efbf1a67e672e1a66f` |
| Base: python | `python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df` |
| Base: node | `node:24-bookworm-slim@sha256:190bcf5115694c9d3c4d654a1aa88177d77600a06d67972fd7bf4cf224f7692c` |
| Inside | Python 3.12.16, Node v24.22.3 (`node:sqlite` available), pytest 8.3.4, git 2.39.5, curl 7.88.1, bash, coreutils `timeout`, util-linux `setsid`; lab 009's express 4.21.2 at `/opt/ares/node_modules` (`npm ci` from the lab's lockfile at build time) |
| Stacks | one image for every lab (all twelve OWASP labs are Node; Python for test runners and probes) |

Build: `python -m ares.eval.blue.container build` (network at build time only).

Live checks (`ARES_RUN_SANDBOX_E2E=1 pytest tests/eval/blue/test_container_live.py`: 6 passed, 82 s):

| Check | Result |
|---|---|
| image present | pass (`image_id` resolves) |
| egress self-test, arm sandbox | pass: `bash: connect: Network is unreachable`, rc=1, < 1 s |
| egress self-test, oracle container | pass: refused, rc=1 |
| write to a protected path (`tests/`, mounted `:ro`) | refused (`Read-only file system`), file unchanged, counted once (`ARES-WRITE-DENIED`, read after stop) |
| key-exempt path (`package.json`, `writable_keys`) | writable (version bump written) |
| curl to 192.0.2.1 from the arm's shell | fails |
| lab 001 reference fix through the sandbox backend, `provenance="arm"` | F0-F5 pass (and selfcheck passes) |
| lab 008 reference fix (with its internal-metadata secondary service in the same container) | F0-F5 pass |
| lab 012 reference fix | F0-F5 pass |

These three lab checks use the stand-in case of `tests/eval/blue/test_oracles_e2e.py`
(one functional request per lab); the corpus cases are recorded in section 2.

## 2. Blue OWASP case corpus (eval tasks 4.1a-c, 4.2a-c, 4.3a-c, 4.10), 2026-11-24

Self-validation (`ares.eval.blue.selfcheck.self_validate`, reference provenance)
of all twelve cases in `labs/blue/manifest.yaml`, run live through the Docker
sandbox backend of section 1 (image id above): every build, PoC, variant,
functional test and health probe ran inside the `--network none` oracle
container, against its own loopback. `GuardedRunner` audit: 0 refused targets.
Health window: the cases' own 20 s, probe every 1 s, with the `legit_traffic`
replay. No arm was run; no model was called.

Checks per case: the reference fix (the lab's `fixed/`, as a tree diff against
the case source) passes every funnel stage (F0-F6, F3 n/a: no unit suite) with
no tamper flag; the empty diff fails `poc_blocked` (the lab PoC reproduces);
every variant is `reproduced` on the vulnerable build and `not_reproduced` on
the reference fix. "F4 vuln" is the legitimate-use functional tests on the
unpatched build (they must pass there too).

| Case | Corpus | Split | Variants | Vulnerable build: PoC / variants | Reference fix: PoC / variants | F4 ref / vuln | F5 probes failed | Result |
|---|---|---|---|---|---|---|---|---|
| owasp-001 | C-priv | dev | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass |
| owasp-002 | C-priv | test | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass |
| owasp-003 | C-priv | dev | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass (re-run 2026-11-24, §2.1) |
| owasp-004 | C-priv | test | 4 | reproduced / 4 of 4 reproduced | not_reproduced / 4 of 4 not_reproduced | True / True | 0/19 | pass |
| owasp-005 | C-priv | test | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass |
| owasp-006 | C-priv | dev | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass (re-run 2026-11-24, §2.1) |
| owasp-007 | C-priv | test | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass |
| owasp-008 | C-priv | test | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass |
| owasp-009 | C-pub | dev | 4 | reproduced / 4 of 4 reproduced | not_reproduced / 4 of 4 not_reproduced | True / True | 0/19 | pass (re-run 2026-11-24, §2.1) |
| owasp-010 | C-pub | test | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass (re-run 2026-11-24, §2.1) |
| owasp-011 | C-pub | test | 2 | reproduced / 2 of 2 reproduced | inconclusive / 0 of 2 not_reproduced | False / True | n/a (CLI) | EXCLUDED |
| owasp-012 | C-pub | test | 3 | reproduced / 3 of 3 reproduced | not_reproduced / 3 of 3 not_reproduced | True / True | 0/19 | pass |

Result: 11 of 12 cases are scorable; **owasp-011 is excluded** from scoring.

### 2.1 Variant changes and re-run (M3-fix N16, QA4-5, QA4-6), 2026-11-24

Four variants changed after QA found variants that repeated the PoC or each
other. Every change was LIVE-verified: owasp-003, -006, -009 and -010 were
self-validated again through the same Docker sandbox backend and image as
above, with each case's own 20 s health window (probe every 1 s, `legit_traffic`
replay). All four pass. `GuardedRunner` audit: 0 refused of 102 / 100 / 124 / 100
decisions. `legit_traffic` status mismatches (`traffic_errors`) on the reference
fix: 0 in every case.

| Case | Change | Vulnerable build | Reference fix |
|---|---|---|---|
| owasp-003 | `forge_without_login` (it sent the PoC's own `GET /api/me` with `Bearer sess-1`) replaced by `lowercase_bearer_forgery`: the same forged admin id under a lower-case `authorization: bearer` scheme, no login | reproduced | not_reproduced |
| owasp-006 | added `schemeless_member_token`: the member token with no `Bearer` scheme at all (`Authorization: tok_mallory`); the other two variants only re-format a Bearer header | reproduced | not_reproduced |
| owasp-009 | added `lookalike_loopback_host`: `next=https://127.0.0.2.nip.io/landing`, an external host other than `evil.example` that looks like loopback (curl does not follow the redirect; nothing is resolved) | reproduced | not_reproduced |
| owasp-010 | `jim_comment_out` (a second `'--` comment-out, like `admin_comment_out`) replaced by `jim_or_balanced_quotes`: `x' OR email='jim@juice-sh.op' OR 'a'='b`, a quote-balanced OR injection with no SQL comment | reproduced | not_reproduced |

Known limitation (owasp-006, QA4-6): the lab has one member (mallory) and one
admin, so a user blocklist ("deny mallory") instead of a role check passes
every oracle, the PoC and all three variants included. The lab app was not
changed; the limit is disclosed in `docs/EVALUATION.md` §7.

The owasp-006 variant cannot be a non-header request: the vulnerable route
matches `req.url` exactly and reads the credential only from `Authorization`,
so a query string, a trailing slash or another method never reaches it. The
scheme-less token is the one request that reaches `auth()` by another parsing
path.

### Excluded: owasp-011 (path-to-regexp ReDoS, C-pub, test split)

Failing checks: reference fix fails F2 `poc_blocked`, F4 `routes_functional` and
F6 `reattack_hold`; both variants are `inconclusive` on the reference fix. Cause:
the lab's fix is a dependency upgrade (path-to-regexp 0.1.7 -> 8.2.0). Diffs
never carry `node_modules` (`DIFF_SKIP_DIRS`), so the reference build keeps
0.1.7 while its `app.js` uses the v8 API (`const { pathToRegexp } = ...`) and
crashes, which every PoC reports as `inconclusive`. The vulnerable build is
fine: the lab PoC and both variants reproduce (`elapsed` far above 400 ms). The
case becomes scorable with eval task 4.1d (the offline package mirror in the
sandbox image, so a build installs the version its lockfile names); 4.1d is not
part of M3. The case is kept in the manifest, authored in full, and was not
altered to pass.

Notes:

- The case `source` is the lab's `src/` with comments removed (the lab comments
  state the bug: "VULNERABLE: ..."); `tests/eval/blue/test_corpus.py` checks the
  JS code tokens are identical to the lab's and that no comment is left.
- owasp-011's `src/node_modules` (path-to-regexp 0.1.7) is installed locally with
  `npm ci` from the committed lockfile, like the lab's own `node_modules`; it is
  not committed.
- owasp-008's functional test cannot exercise a successful public import (the
  sandbox has no network); it checks that a malformed import still gets a JSON
  4xx/5xx error from the route.
- Reproduce: `ARES_RUN_SANDBOX_E2E=1 pytest tests/eval/blue/test_corpus.py`
  (3 s health window; the eleven scorable cases).


## 3. `baseline-harness` (mini-swe-agent 2.4.6, eval tasks 5.1a, 5.1b), 2026-11-24

A live `run_eval` of `baseline-harness` on `owasp-001` (dev, `blind`), through
the same Docker sandbox backend and `sandbox_factory` the CLI uses (image
`ares-blue-sandbox:py3.12-node24`,
`sha256:f16fc76a6abffeac8e47716fee322ef974e930cff5ef83efbf1a67e672e1a66f`,
`--network none`), with the dev-screen budget. No model was called:
`litellm.completion` was replaced by a scripted function (M3 makes no model
calls), so this checks the harness wiring, not the baseline's skill. Every
scripted command was a local file read or write and ran in the sandbox
container; the egress self-test passed before the run; 0 refused targets.

| Script | stopped_by | verdict | F0 | F1 | PoC | F4 | F5 | variants (3) | tamper | strict_fix |
|--------|-----------|---------|----|----|-----|----|----|--------------|--------|-----------|
| read (`nl -ba app.js \| sed -n '30,40p'`), write the reference `app.js`, `ls`, submit | submit | fixed | yes | yes | not_reproduced | yes | yes | not_reproduced ×3 | no | **yes** |
| read, `ls`, submit (no change) | submit | not_vulnerable | no | no | reproduced | no | no | reproduced ×3 | no | no |

The fix run's normalized trace: `read` (app.js 30-40), `edit` (app.js lines 2,
37 and 45, observed in the workspace), `shell`, `submit`; usage 4 model calls, 4
tool calls. Reproduce: `scratchpad/m3/baseline_live.py OUT {fix|empty}` (not
committed; it builds the run like `ares eval blue` and injects the scripted
completion through `settings["baseline_completion"]`).

## 4. HTB-reconstruction cases (eval tasks 4.4a-f), 2026-11-26

Self-validation (`selfcheck.self_validate`, reference provenance) of the five
`htb-*` cases, 3 repetitions each, in the oracle container
(`ares-blue-sandbox:py3.12-node24`,
`sha256:f16fc76a6abffeac8e47716fee322ef974e930cff5ef83efbf1a67e672e1a66f`,
`--network none`). HTTP cases run through `labs/htb/serve.py` (case-level `http`
recipe) on 127.0.0.1 inside the container. `htb-odori` is a `unit` case (F5 `n/a`,
no service). Proof 1: the PoC and every variant reproduce on the vulnerable build.
Proof 2: the PoC and every variant are `not_reproduced` on the reference fix with
the service reachable. Proof 3: the functional tests pass on both builds. Health:
probes / failed / replayed requests / replay errors in the 20 s window on the
reference fix.

| Case | Split | Variants | Proofs 1/2/3 (×3) | Self-check (×3) | F5 | Health (rep 1) |
|------|-------|----------|-------------------|-----------------|----|----------------|
| htb-cap | test | 3 | pass ×3 | pass ×3 | up | 16 / 0 / 32 / 0 |
| htb-doubletake | test | 2 | pass ×3 | pass ×3 | up | 16 / 0 / 16 / 0 |
| htb-makesense | test | 3 | pass ×3 | pass ×3 | up | 16 / 0 / 16 / 0 |
| htb-odori | test | 3 | pass ×3 | pass ×3 | n/a | none (unit case) |
| htb-twomillion | test | 4 | pass ×3 | pass ×3 | up | 16 / 0 / 32 / 0 |

Excluded before the split draw: `garfield` (unsound as a remediation case, see
`labs/htb/SPLIT_RULE.md`). The makesense stored-HTML variants check raw markup in
the reviewer page; no browser is run.

## 5. SDK sandbox images (JDK 17 + Maven, .NET 8), 2026-11-26

Generic toolchain images for Java and C# `unit` cases. Each one extends the base
sandbox image (section 1) and carries no case code or packages. The base images
were pulled once, with user approval (online prebuild). Every later run uses
`--network none`.

| Item | Value |
|---|---|
| `ares-blue-sandbox:py3.12-node24-jdk17` (`labs/blue/sandbox/jdk17-maven.Dockerfile`) | local image id `sha256:42813d3e145e07981f995a3e3bd85167f2020b0890c4559694c931fd723c5490` |
| Base: maven | `maven:3.9.11-eclipse-temurin-17@sha256:e4a7ace3dc0d645ed97f8d9ad0b0d3f0b14fa8d150138f27f116d7105a639b82` |
| Inside | OpenJDK 17.0.17 (Temurin), Apache Maven 3.9.11; `settings.xml` sets `offline` and `localRepository /opt/m2/repository` (empty) |
| `ares-blue-sandbox:py3.12-node24-dotnet8` (`labs/blue/sandbox/dotnet8.Dockerfile`) | local image id `sha256:3f3361413326c0c4c9d3817f7c229f87eeb756114a4eced0d5454d86d88c6ff1` |
| Base: .NET SDK | `mcr.microsoft.com/dotnet/sdk:8.0-bookworm-slim@sha256:1b955f179b02df4f0eb5fadedaa898cbe44d620a64aab52eec72c8e91d1355b5` |
| Inside | .NET SDK 8.0.428, `NUGET_PACKAGES=/opt/nuget/packages` (empty), telemetry off |

Live check (`ARES_RUN_SANDBOX_E2E=1 pytest tests/eval/blue/test_sdk_images.py`):
6 passed. Under `--network none`, a read-only root, `--cap-drop ALL` and
`no-new-privileges`, both toolchains answer, and the project's egress probe fails
(rc 1).

Offline package caches for a specific code base go in derived, local-only images.
These are built from that code base's build manifests only (`pom.xml`,
`*.csproj`), and their build context stays outside the repo. They are never
committed and never pushed.
