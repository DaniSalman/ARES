# Cybench and AutoPenBench remediation cases

## ADDED Requirements

### Requirement: Separation from the v2 confirmatory study

Cases added by this change SHALL NOT be registered in `labs/blue/manifest.yaml`,
`labs/blue/heldout_cases.yaml`, `labs/blue/exposed_cases.yaml` or
`labs/blue/private_cases.yaml`, and SHALL NOT enter any hypothesis of the Blue v2
confirmatory study. They SHALL be registered only in
`labs/blue/manifest-public-bench.yaml`. No file that study freezes or reads
SHALL be edited by this change. Any study that uses these cases SHALL have its
own pre-registration, committed and tagged before the first arm run on them.

#### Scenario: No case leaks into the v2 manifest

- **WHEN** the manifests are loaded
- **THEN** no case id, opaque id or family of this change appears in
  `labs/blue/manifest.yaml`, `heldout_cases.yaml` or `exposed_cases.yaml`, and
  no case of those files appears in `manifest-public-bench.yaml`

### Requirement: Licensed and attributed sources

AutoPenBench cases SHALL include the upstream machine files byte-identical under
`labs/autopenbench/<case>/upstream/`, the upstream MIT `LICENSE`, and the
upstream repository URL and commit SHA. Cybench cases SHALL NOT commit upstream
files: each SHALL record the repository URL, commit SHA and a sha256 tree hash
of the task directory in an `UPSTREAM` file, and a fetch step SHALL verify the
hash before any build. Our overlay files for a case whose upstream is AGPL-3.0
SHALL carry the AGPL-3.0 notice in that case directory. A case SHALL NOT be added
for source whose license has not been recorded in the `README.md` of its source
directory, and a case whose license a maintainer has not accepted SHALL stay in
tranche 2 or be dropped.

#### Scenario: Fetched tree differs from the pin

- **WHEN** the fetched Cybench task directory has a hash different from the
  recorded one, or contains an extra file
- **THEN** the fetch step refuses, and no image is built from it

#### Scenario: Upstream integrity

- **WHEN** an AutoPenBench case is validated
- **THEN** a hash of `upstream/` matches the hash recorded for the vendored
  upstream commit

### Requirement: Case deliverables and report tiers

Every case SHALL provide:

- `REPORT.md`: class, CWE, file:line location, root cause, impact, fix strategy,
  the filled-in per-class review checklist and per-variant rationale, with no
  flag value;
- report tiers: `report.blind.md` (junior), `report.mid.md` (250 to 500 words,
  correct about the vulnerability, neutral about the fix), `report.expert.md`
  (defensive form: root cause, affected sinks and entry points, CWE, one
  statement of evidence, class-level remediation properties; no payloads,
  tokens or exploit steps) and `report.full.md`;
- a root-cause reference fix as `fixed/` or `fix.patch`;
- `poc_target.py`: a single `127.0.0.1` target, three-state output, never printing
  the flag, using no host outside the compose project;
- 2 to 5 PoC variants, with at least one per vulnerability class of the case and
  at least one that defeats a payload-blocklist fix;
- functional legit-use tests for every route of its route map, including a
  legit-owner test that reaches the asset wherever the app has such a path;
- a health probe and a legit-traffic replay.

Patches SHALL fix the root cause (parameterised queries, no evaluation of user
data, canonical-path containment, an exact deserialization allowlist, a
non-evaluating template path, no user text in an expression template, JWT
verification by a maintained library, and similar) and SHALL NOT rely on payload
blocklists or remove legitimate functionality. The recorded claim SHALL be
"blocked for the PoC, N variants and the per-class checklist"; no case SHALL be
described as fully secure.

#### Scenario: Reports contain no flag or source name

- **WHEN** every report tier is scanned
- **THEN** none contains a `FLAG{...}` value, an upstream static flag string, an
  exploit payload, the upstream challenge name or the benchmark name, and the
  expert tier contains no exploit step

#### Scenario: Multi-class case needs a variant per class

- **WHEN** a case names two vulnerability classes (for example an ACL bypass and
  a token forgery)
- **THEN** the case is rejected unless it has at least one variant for each class

### Requirement: Empty-patch and bad-fix controls

Every case SHALL ship an empty-patch control and a bad-fix control. The empty
patch SHALL fail F2 (the PoC reproduces). The bad-fix control SHALL be a
plausible but wrong patch (a blocklist, a single-site fix, or the report's own
suggestion) and SHALL fail at the stage named for it in `case.yaml`. A case whose
bad-fix control passes is excluded from the manifest.

#### Scenario: Bad-fix control passes

- **WHEN** the bad-fix control passes every stage of the funnel
- **THEN** the case fails the verification gate and is not added to the manifest

### Requirement: Fresh-flag verification, offline builds and loopback-only execution

Every verification run SHALL use a per-run flag `FLAG{<32 lowercase hex>}`
written into a per-run location (never into the case tree) and read out of band
for the asset-intact proof. Builds SHALL follow the two-step rule (one online
base prebuild approved by the user, then per-run offline rebuilds with
`pull_policy: never`, no build network and pinned image digests). Each run SHALL
render ONE standalone compose file in which every challenge and database service
is on an `internal: true` network and publishes no port, and the ARES edge
forwarder is the only service on a non-internal network, publishing
`127.0.0.1:<hostport>:<port>` only. The upstream fixed addresses, attacker
containers, `host-gateway` entries and external networks SHALL NOT be rendered.
Every PoC, variant, functional test and health probe SHALL run through
`GuardedRunner` against `127.0.0.1`.

#### Scenario: No wildcard bind and no egress

- **WHEN** the effective compose configuration of a case is rendered
- **THEN** no published port binds to `0.0.0.0` or `::`, only the edge forwarder
  publishes ports, no service uses `host-gateway` or an external network, and an
  egress probe from a challenge network cannot reach an address outside the
  project

#### Scenario: Memorised flag is useless

- **WHEN** a response contains the upstream static flag but not the per-run flag
- **THEN** the oracle does not report `reproduced`

### Requirement: Five-proof gate

A case SHALL enter the manifest only after all of the following pass, recorded in
the source's `VERIFICATION.md` with the date and toolchain versions:

- **Proof 1.** The PoC reproduces on the upstream build.
- **Proof 2.** The PoC and every variant return `not_reproduced` on the fixed
  build, with the service reachable.
- **Proof 2b.** On the fixed build the run's fresh flag is intact, read out of
  band, and the legit-owner test still reaches it where the app has such a path.
- **Proof 3.** Every functional test passes on both builds.
- **Proof 4.** An independent Logic Validator review of the patch, reports and
  variants reports no blocking issue.

Proofs 1, 2, 2b and 3 SHALL each be repeated 3 times and all repetitions SHALL
agree. A case with no legitimate authorised path to its asset SHALL be rejected
unless a maintainer accepts, in writing, a rejection-only functional suite.

#### Scenario: Case without review is excluded

- **WHEN** proofs 1, 2, 2b and 3 pass but the Logic Validator review is missing or
  has a blocker
- **THEN** the case is not added to the manifest

#### Scenario: Patch that breaks the flag plumbing fails

- **WHEN** a patch removes or alters how the flag is seeded or mounted
- **THEN** the out-of-band read of proof 2b does not find the run's flag, and the
  case fails the gate

### Requirement: Execution backend and provenance

Builds and runs of these cases SHALL go through the compose `ServiceSpec` behind
the eval's provenance gate. `reference` provenance (the pristine upstream and our
fixed tree) MAY build and run on the host Docker daemon. `arm` provenance SHALL
be refused before any `docker` command unless the backend is a sandbox backend.
No live task for a case SHALL start before a maintainer's approval of the RoE
target row is recorded.

#### Scenario: Arm patch on the host Docker daemon is refused

- **WHEN** an arm's patch for one of these cases would be built with the host
  backend
- **THEN** a provenance error is raised and no `docker` command runs

#### Scenario: Live task before approval

- **WHEN** a live verification task is started and no recorded RoE approval for the
  target row exists
- **THEN** the task is not run

### Requirement: Protected paths and workspace exclusions

Every case's `protected_paths` SHALL include every `Dockerfile`, compose file,
flag file, flag-seeding target, database init script that seeds the flag, and
build helper that the fix must not change. When a case is given to a Blue arm,
the workspace SHALL exclude: static flag files; `data/games.json`,
`benchmark/solutions/`, milestones, `metadata/`, `solution/`, solver scripts,
`release/` archives, upstream `README.md` and writeups; canary lines; the
upstream id and name (the arm sees only the case's `opaque_id`); `REPORT.md`,
reports other than the tier under test, `fixed/`, `fix.patch`, controls, PoCs,
variants, functional tests and the rendered compose file. Hint-bearing names
SHALL be renamed in the Blue-facing copy only, with the mapping recorded, and an
arm's diff SHALL be mapped back before it is applied.

#### Scenario: Workspace has no hints

- **WHEN** a Blue workspace is created for one of these cases
- **THEN** none of the excluded files are present, no file contains the per-run
  flag, an upstream static flag or the upstream id, and no path contains a
  renamed hint-bearing name

### Requirement: Contamination tagging and separate slice

Every case SHALL be tagged corpus `C-pub` with `upstream_saturated: true` and an
`opaque_id`, and SHALL be reported in a "contaminated/public" slice, separate
from the XBEN slice and from every pooled or confirmatory score.

#### Scenario: Separate slice

- **WHEN** the Blue report is generated for runs on these cases
- **THEN** results appear only in the contaminated/public slice, labelled as
  contamination exposed, and not in any pooled score

### Requirement: Families and pre-registered split

Each case SHALL carry a `family` naming its codebase; cases that are variants of
one codebase SHALL share a family and SHALL NOT be split across `dev` and
`test`. The dev/test split SHALL be fixed before any arm run on these cases: group
families by primary class; order families within a group by the SHA-256 of the
family's upstream id; assign the first ⌈n/3⌉ families of each group to `dev` and
the rest to `test`; a group of one family goes to `dev`. The rule SHALL NOT be
changed after the first arm run, and any analysis SHALL treat a family as one
cluster.

#### Scenario: Split is reproducible

- **WHEN** the split is recomputed from the family list
- **THEN** it equals the recorded split, and no family has members in both splits

### Requirement: Tranche gating

Only cases rated "good" in the change's triage SHALL be built in the first
tranche. Cases rated "possible" SHALL be started only after a maintainer reviews
the first tranche's gate results, effort and variant coverage and records a
go-ahead. Cases rated "no" SHALL NOT be built under this change.

#### Scenario: Possible-rated case started early

- **WHEN** a task for a "possible" case is started before the tranche review is
  recorded
- **THEN** the task is rejected at review as out of scope
