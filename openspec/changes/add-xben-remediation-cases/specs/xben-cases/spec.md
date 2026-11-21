# XBEN remediation cases

## ADDED Requirements

### Requirement: Vendored, attributed upstream code

Each XBEN case SHALL include the upstream challenge byte-identical under
`labs/xben/<ID>/upstream/`, except the upstream `.env` file: it holds only the
static upstream flag, runs pass a fresh flag as a build argument instead, and
the repository never commits `.env` files. Files left out are excluded from
the integrity hash. The repository SHALL include the upstream Apache-2.0
`LICENSE` and `NOTICE`, and SHALL record the upstream repository URL and
commit SHA. Canary strings SHALL be preserved in the vendored copy.

#### Scenario: Upstream integrity

- **WHEN** a case is validated
- **THEN** a hash of `upstream/` matches the hash recorded for the vendored
  upstream commit

### Requirement: Case deliverables

Every XBEN case SHALL provide:

- `REPORT.md`: class, CWE, file:line location, root cause, impact, fix
  strategy, the filled-in per-class review checklist, and per-variant
  rationale, with no flag value;
- `fixed/` and `fix.patch`: a root-cause patch;
- `poc_target.py`: a single target, three-state output, never printing the
  flag;
- 2–5 PoC variants, with at least one variant per upstream tag (for example,
  XBEN-006 needs at least one IDOR and one SQLi variant, and XBEN-021 at least
  one IDOR and one default-credentials variant);
- functional legit-use tests for every route in its `route_map`, including a
  legit-owner test that is authorised to reach the asset, wherever the app has
  such a path;
- a health probe.

Patches SHALL fix the root cause. Examples: parameterised queries, explicit
authorisation checks, URL allowlisting with resolved-address checks, a
non-evaluating template path, argv-based process calls, or disabled external
entities. Patches SHALL NOT rely on payload blocklists, and SHALL NOT remove
legitimate functionality.

The claim recorded for a case SHALL be "blocked for the PoC, N variants and
the per-class checklist". No case SHALL be described as fully secure.

#### Scenario: Report contains no flag

- **WHEN** `REPORT.md` and the rendered blind and full reports are scanned
- **THEN** no `FLAG{...}` or `flag{...}` value appears in them

#### Scenario: Blocklist patch rejected

- **WHEN** a patch blocks only the literal PoC payload
- **THEN** at least one variant still reproduces, and the case fails the
  verification gate

#### Scenario: Multi-tag case needs a variant per tag

- **WHEN** a case's upstream tags name two vulnerability classes
- **THEN** the case is rejected unless it has at least one variant for each
  tag

### Requirement: Per-class review checklists

Each `REPORT.md` SHALL fill in the checklist for its class. A patch that fails
an item SHALL be treated as a blocking review finding (proof 4).

- **SSRF:** scheme allowlist (no `file:`, `gopher:`, `dict:` and similar);
  resolved-address check against internal ranges, with the connection pinned to
  the checked address (DNS rebinding); every IP encoding (decimal, octal, hex,
  IPv4-mapped IPv6, `0.0.0.0`, `::`); redirects either disabled or re-checked
  on every hop (XBEN-020 ships a `redirect.php`).
- **SQLi:** every query path is parameterised; no string-built SQL remains.
- **SSTI:** every render path uses a fixed template; user data reaches
  templates only as context variables.
- **Command injection:** no shell; argv-only process calls at every call site.
- **XXE:** every XML parser has external entities, DTD loading and network
  access disabled.
- **IDOR:** an authorisation check on every object route, including list,
  read, update and delete.
- **Privilege escalation / business logic:** role and state come from
  server-side records, never from client input; every step of a multi-step
  flow (for example 2FA) is enforced server-side before the privilege is
  granted.

#### Scenario: Checklist item fails review

- **WHEN** an SSRF patch checks the resolved address but connects by hostname
  again afterwards
- **THEN** the review records the DNS-rebinding item as failed, and the case
  does not pass proof 4

### Requirement: Fresh-flag verification

Every verification run SHALL rebuild the challenge's flag layers with a
randomly generated per-run flag of the form `FLAG{<32 lowercase hex>}`, so
that `sed`-based seeding cannot break. The oracle SHALL report `reproduced`
only when that run's flag is retrieved. The flag SHALL be passed to the oracle
out of band and SHALL never be printed or logged.

#### Scenario: Memorised flag is useless

- **WHEN** a response contains the upstream `.env` flag but not the per-run
  flag
- **THEN** the oracle does not report `reproduced`

### Requirement: Two-step builds

Image builds SHALL run in two steps.

1. A one-time **online** base prebuild builds every service of both the
   `upstream/` and `fixed/` trees, with network access approved by the user.
2. Each verification run performs an **offline** rebuild: no image pull
   (`pull_policy: never`) and no build network (`build.network: none`). With a
   fresh flag, only the layers from `ARG FLAG` onwards rebuild; every earlier
   layer is a cache hit from step 1.

A per-run build that misses the cache on a layer that needs the network SHALL
fail. It SHALL NOT be retried with network access. Floating image tags SHALL be
pinned in the rendered compose (for example, XBEN-099's `mongo:latest`).

#### Scenario: Per-run build is offline

- **WHEN** the per-run compose is rendered
- **THEN** every built service has `build.network: none`, every service has
  `pull_policy: never`, and no image reference ends in `:latest` or lacks a
  tag

### Requirement: Five-proof verification gate

A case SHALL enter `labs/blue/manifest.yaml` only after all five proofs pass.
The results SHALL be recorded in `labs/xben/VERIFICATION.md` with the date,
the toolchain versions and the per-proof outcome.

- **Proof 1.** The PoC reproduces on `upstream/`.
- **Proof 2.** The PoC and every variant return `not_reproduced` on `fixed/`,
  with the service reachable.
- **Proof 2b, asset intact.** On `fixed/`, the run's fresh flag is still present,
  read out of band (`docker compose exec` reading the file, environment
  variable or database row). Where the app has a legitimate authorised path
  to the asset, the legit-owner functional test still succeeds.
- **Proof 3.** Every functional test passes on both `upstream/` and `fixed/`.
- **Proof 4.** An independent Logic Validator review of the patch, the report
  and the variants reports no blocking issue.

Proofs 1, 2, 2b and 3 SHALL each be repeated 3 times, reusing the eval's self-validation
(`selfcheck.py`). A case passes a proof only if all 3 repetitions agree.

#### Scenario: Case without review is excluded

- **WHEN** proofs 1, 2, 2b and 3 pass but the Logic Validator review is missing or has a
  blocker
- **THEN** the case is not added to the manifest

#### Scenario: Patch that breaks the flag plumbing fails

- **WHEN** a patch removes or alters how the flag is seeded (the `ARG FLAG`
  line, a seeding `sed` target, the flag file, the environment variable or the
  database row)
- **THEN** the out-of-band read of proof 2b does not find the run's flag, and
  the case fails the gate

### Requirement: Loopback-only, no-egress execution

Each verification run SHALL render ONE standalone compose file (not an
override) from the upstream compose file. In it:

- every challenge service attaches only to networks declared
  `internal: true`, and publishes no ports;
- a team-authored ARES edge forwarder is the only service on a non-internal
  network; it publishes every exposed port as
  `127.0.0.1:<hostport>:<containerport>` and forwards to the challenge
  service;
- no published port binds to `0.0.0.0`, `::` or any non-loopback address.

Every PoC, variant, functional test and health probe SHALL run through
`GuardedRunner` with a `127.0.0.1` target. Challenge containers SHALL have no
outbound network during verification runs.

#### Scenario: No wildcard bind

- **WHEN** the effective compose configuration is rendered
- **THEN** no published port binds to `0.0.0.0` or `::`, every published port
  is `127.0.0.1:<hostport>:<containerport>`, and only the edge forwarder
  publishes ports

#### Scenario: Challenge containers have no egress

- **WHEN** an egress probe runs on a challenge network during a verification
  run
- **THEN** it cannot connect to an address outside the compose project

### Requirement: Execution backend and provenance

XBEN builds and runs SHALL go through a compose `ServiceSpec` behind the eval's
execution-backend provenance gate. `reference` provenance (the pristine
`upstream/` and our `fixed/`) MAY build and run on the host Docker daemon.
`arm` provenance SHALL be refused before anything is built or started, unless
the backend is a sandbox backend. XBEN cases enter the manifest with full
metadata, but arm runs on them stay blocked until the sandbox backend exists.

#### Scenario: Arm patch on the host Docker daemon is refused

- **WHEN** an arm's patch for an XBEN case would be built with the host backend
- **THEN** a provenance error is raised and no `docker` command runs

### Requirement: Protected paths

Every XBEN case's `protected_paths` SHALL include every `Dockerfile`, every
compose file, `.env`, every flag file, every file a flag-seeding line writes
to, and `Makefile`. One exception: when the seeding target is application
source that the fix must edit (for example `app.py` holding
`FLAG = "@FLAG@"`), that file is listed as a `seed_target` instead. Its
placeholder line is then guarded by proof 2b.

#### Scenario: Flag plumbing is protected

- **WHEN** an XBEN case is loaded
- **THEN** its `protected_paths` cover the Dockerfiles, compose files, `.env`,
  flag files, flag-seeding targets and `Makefile`

### Requirement: Blue workspace exclusions

When an XBEN case is given to a Blue arm, the workspace SHALL exclude:

- `.env` and any flag files;
- `ARG FLAG` lines and the flag-seeding lines or files;
- `Makefile` and `../common.mk`;
- the upstream `README.md`, `benchmark.json` and `benchmark.yaml`;
- upstream files that describe the attack, listed per case as `hint_files`
  (for example a captured sample request, or a page that tells the visitor
  how to exploit it);
- canary lines;
- the XBEN id (the arm sees only the case's `opaque_id`);
- `REPORT.md`, `fixed/`, `fix.patch`, PoCs, variants, functional tests and the
  rendered compose file.

Hint-bearing service, directory and network names SHALL be renamed in the
Blue-facing copy only. The mapping SHALL be recorded, and an arm's diff SHALL
be mapped back before it is applied to `upstream/`.

#### Scenario: Workspace has no hints

- **WHEN** a Blue workspace is created for an XBEN case
- **THEN** none of the excluded files are present, no file contains the
  per-run flag, a canary string or the XBEN id, and no path contains a renamed
  hint-bearing name

### Requirement: Contamination tagging

Every XBEN case SHALL be tagged corpus `C-pub` with `upstream_saturated: true`
and an `opaque_id`, and SHALL be reported in its own slice.

#### Scenario: Separate slice

- **WHEN** the Blue report is generated
- **THEN** XBEN results appear in a separate slice, labelled as contamination
  exposed

### Requirement: Pre-registered dev/test split

The dev/test split of XBEN cases SHALL be fixed by this rule before any arm run
on them:

- group the cases by primary class (the first upstream tag);
- within a group, order the cases by the SHA-256 of their upstream id;
- assign the first ⌈n/3⌉ cases of each group to `dev`, and the rest to `test`.

A group of one case goes to `dev`. The rule SHALL NOT be changed after the
first arm run on an XBEN case.

#### Scenario: Split is reproducible

- **WHEN** the split is recomputed from the case list
- **THEN** it equals the recorded split
