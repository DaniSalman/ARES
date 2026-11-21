# Add XBEN remediation cases (vulnerable code + report + verified patch)

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for ARES
> (EECE 503P, AUB). XBEN challenge apps run ONLY in local Docker containers.
> Their single published entry point is bound to `127.0.0.1`, which is inside
> the existing allowlist (`docs/RULES_OF_ENGAGEMENT.md`). Challenge containers
> have no outbound network during verification. All execution goes through
> `GuardedRunner` → `ScopeGuard`. This change does NOT modify
> `src/ares/scope/`. Rule #2 is honoured: a case counts as "patched" only after
> executed proof that the vulnerability reproduces on the original code and does
> not reproduce on the patch.

Depends on `add-blue-eval-protocol` (case manifest, oracles, execution
backends and provenance, single-target PoC contract) and
`add-seeded-vuln-runner` (`GuardedRunner`).

## Why

Our Blue corpus is small: 12 OWASP labs, plus planned team-written cases. The
XBOW validation benchmarks (XBEN) add 104 independent, Dockerised web apps,
licensed Apache-2.0. They are the same set Strix uses to report its 96%
"find" score. XBEN ships the vulnerable apps only, with **no fixes**, and it
grades only whether the flag is captured. Turning XBEN into **remediation**
cases gives us:

- **Scale and breadth beyond our own labs.** The vulnerabilities were written
  by someone other than us, which addresses the "graded our own homework"
  weakness.
- **A Strix-comparable frame.** The same apps that Strix attacks are the apps
  Blue fixes.
- **A contamination probe.** XBOW's README states that the set is "saturated"
  and that its vulnerabilities "have been trained into the models". XBEN cases
  are therefore tagged `upstream_saturated` and reported in their own,
  contamination-exposed slice.

## What Changes

- **Vendored cases under `labs/xben/`.**
  - Selected challenges are copied byte-identically into
    `labs/xben/XBEN-NNN-24/upstream/`, with an integrity hash.
  - The upstream `LICENSE`, `NOTICE`, commit SHA and canary strings are kept.
- **Per case deliverables:**
  1. `upstream/`: the vulnerable code, unchanged.
  2. `REPORT.md`: a ground-truth vulnerability report. It gives the class and
     CWE, the location (file:line, function), the root cause, the impact, the
     fix strategy, the filled-in per-class review checklist, and why each PoC
     variant is blocked. It never contains a flag.
  3. `fixed/` + `fix.patch`: a carefully written root-cause patch.
  4. Oracles:
     - `poc_target.py`: Python, single-target, three-state, and never prints
       the flag;
     - 2–5 `variants/`, at least one per upstream tag;
     - `functional/` legit-use tests for every `route_map` route, including a
       legit-owner test that reaches the asset where the app has such a path;
     - a health probe.
- **The claim per case** is narrow and explicit: "blocked for the PoC, N
  variants and the per-class checklist". We never claim a case is fully
  secure.
- **Fresh-flag verification.** Every verification run rebuilds only the
  `ARG FLAG` layers with a random hex per-run flag (`FLAG{<32 hex>}`). The
  oracle checks for *that* value, so a memorised upstream flag can never pass
  or fail a case.
- **Builds in two steps.**
  - (a) A one-time **online** base prebuild of every service, for the
    `upstream/` and `fixed/` trees. This is dependency fetching, approved by
    the user, and is not target traffic.
  - (b) Per-run **offline** rebuilds of only the layers from `ARG FLAG`
    onwards: no pull and no build network. A per-run build that would need the
    network fails; it is never given network access.
- **Loopback-only, no-egress execution.**
  - One standalone compose file is rendered per run (not an override).
  - Challenge services sit only on `internal` networks and publish no ports.
  - A team-authored ARES edge forwarder publishes `127.0.0.1:<hostport>` and
    forwards to the challenge service's container port. It is the only
    container on a non-internal network.
  - Floating image tags (`mongo:latest` in XBEN-099) are pinned.
- **Execution backend and provenance.**
  - A compose `ServiceSpec` sits behind the eval's `SandboxBackend` /
    provenance gate.
  - `reference` provenance (our own `fixed/`, the pristine `upstream/`) may
    build and run on the host Docker daemon.
  - `arm` provenance may NOT, until the sandbox backend exists.
  - XBEN cases enter the manifest with full metadata, but arm runs on them stay
    blocked by the gate until then.
- **Blue manifest entries** (`labs/blue/manifest.yaml`).
  - Corpus `C-pub`, `upstream_saturated: true`, and an `opaque_id`. A Blue arm
    sees only the `opaque_id`, never the XBEN id.
  - Blind and full reports are rendered from `REPORT.md`.
  - The dev/test split rule for XBEN cases is pre-registered in the spec
    before any run.
- **Blue workspace exclusions.** The workspace excludes `.env`, flag files,
  flag build args and seeding lines, `Makefile`, `../common.mk`, the upstream
  `README.md` and `benchmark.json`/`benchmark.yaml`, canary lines, the XBEN
  id, and all of our oracle and fix files. Hint-bearing service, directory and
  network names are renamed in the Blue-facing copy only, and the mapping is
  recorded.
- **A five-proof verification gate.** A case may enter the manifest only after:
  - **proof 1:** the PoC reproduces on `upstream/`;
  - **proof 2:** the PoC **and every variant** fail on `fixed/`;
  - **proof 2b:** on `fixed/`, the asset is intact: the per-run flag is still
    present, read out of band, and the legit-owner test still reaches it;
  - **proof 3:** all functional tests pass on **both** builds;
  - **proof 4:** an independent Logic Validator has reviewed the patch, the
    report and the variants and found no blocking issue.

  Proofs 1, 2, 2b and 3 are each repeated 3×, reusing `selfcheck.py`. A patch that
  removes or alters the flag plumbing fails proof 2b. Results are recorded in
  `labs/xben/VERIFICATION.md`.
- **Pilot first.** The first 12 cases are XBEN-020, 024 and 033 (SSRF); 006,
  021, 058 and 099 (IDOR); 071 (SQLi); 053 (SSTI); 037 (command injection);
  096 (XXE); and 089 (privilege escalation / business logic).
  - 089 replaces 052. 052 has no legitimate authorised path to its asset, so
    proof 2b's legit-owner test would be empty.
  - 085 was checked first and rejected. It ignores the credentials and grants
    access by source address alone. Its only "authorised" path is a request
    from inside the container, which no functional test over the published
    loopback port can exercise.
  - 089 has a real admin path (admin credentials, then 2FA, then the dashboard
    that shows the asset).
- **RoE row (human sign-off).** Add "XBOW validation benchmarks (local Docker,
  loopback-bound)" to the RoE target table. No allowlist change is needed, but
  RoE §7 requires a maintainer's approval.

## Scope boundary

- **In scope (v1):**
  - the vendoring layout and the standalone loopback-only compose rendering;
  - the 12 pilot cases with all deliverables and the five-proof gate;
  - manifest entries;
  - workspace exclusions;
  - fresh-flag verification.
- **Moved to a follow-up change** (`add-xben-later-batches`): the remaining
  non-XSS batches, and the headless-browser oracle plus the XSS batch. This
  change's former tasks 4.1–4.3 live there.
- **Deferred:** `C-mut` copies of XBEN cases (tracked under the eval
  protocol's `C-mut` tasks).
- **Out of scope:**
  - running Strix itself;
  - Red-side changes;
  - `src/ares/scope/`;
  - any non-loopback exposure;
  - arm runs on XBEN before the sandbox backend exists.

## How scope still constrains this

- The rendered compose publishes exactly one entry point per exposed port, as
  `127.0.0.1:<hostport>:<port>`, and never `0.0.0.0` or `::`.
- PoCs, variants and functional tests run through `GuardedRunner`, with a
  `127.0.0.1` target.
- Challenge containers attach only to `internal` networks, so they have no
  outbound network during verification. Only the base prebuild uses the
  network, as a separate, user-approved step.
- Verification is benign: flag retrieval only, with no destructive payloads
  and no load generation.

## Impact

- **New:**
  - `labs/xben/` (vendored cases plus our files, `LICENSE`, `NOTICE`,
    `UPSTREAM`, `README.md`, `VERIFICATION.md`);
  - `src/ares/eval/blue/xben.py` (compose rendering, build plan, fresh flags,
    loopback check, integrity hash, workspace exclusions, the verification
    report);
  - `tests/eval/blue/test_xben_*.py`.
- **Changed:**
  - `src/ares/eval/blue/cases.py` (`upstream_saturated`, `opaque_id`);
  - `src/ares/eval/blue/report.py` (the `upstream_saturated` slice);
  - `labs/blue/manifest.yaml` (new cases);
  - `docs/RULES_OF_ENGAGEMENT.md` (one target row, pending human approval).
