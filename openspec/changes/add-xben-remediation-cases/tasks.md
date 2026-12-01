# Tasks — add-xben-remediation-cases

> Restate authorization + scope at the top of any agent session (AGENTS.md §8).
> Loopback-only; challenge containers have no egress. Never print a flag. The
> one-time base prebuild needs network access (user-approved); per-run builds
> and verification runs do not. Live tasks need Docker running.

## 1. Infrastructure

- [x] 1.1 Vendor the upstream `LICENSE`, `NOTICE` and the commit SHA into
      `labs/xben/`, plus a `README.md` (layout, attribution, contamination
      note).
- [x] 1.2 `src/ares/eval/blue/xben.py`:
      - render ONE standalone compose file per run: challenge services on
        `internal` networks only; the ARES edge forwarder publishes
        `127.0.0.1:<hostport>:<containerport>`; `build.network: none`,
        `pull_policy: never`, pinned image tags;
      - fresh hex flags and the two-step build plan (online base prebuild,
        offline per-run rebuild of the `ARG FLAG` layers);
      - start, health-wait and teardown (`down -v`);
      - the loopback and offline checks on the rendered file;
      - the out-of-band flag probe (proof 2b), which never prints the flag.
      Add tests with a fake docker runner.
- [x] 1.3 Add an upstream-integrity hash check, plus workspace exclusions for
      XBEN cases (files, flag lines, canary lines, the XBEN id, hint-bearing
      names renamed with a recorded mapping, and the diff path mapping back).
      Add tests.
- [x] 1.4 Add a `VERIFICATION.md` generator from recorded proof results (proofs
      1, 2, 2b, 3 and 4; 3 repetitions each for proofs 1, 2, 2b and 3).
- [x] 1.5 Put a compose `ServiceSpec` behind the eval's `SandboxBackend` /
      provenance gate: `reference` provenance (`upstream/`, `fixed/`) may
      build and run on the host Docker daemon; `arm` provenance is refused
      before any `docker` command until the sandbox backend exists. Add tests.
- [ ] 1.6 (live) Run the one-time online base prebuild for the pilot cases
      (`upstream/` and `fixed/`), and record the image digests, including the
      pin that replaces XBEN-099's `mongo:latest`.
- [ ] 1.7 (live) Run the egress probe on every pilot case's internal networks
      and record the result.

## 2. Pilot cases

Each task covers one case and delivers: `upstream/`, `REPORT.md` (with the
per-class checklist), `fixed/` + `fix.patch`, `poc_target.py`, the variants
(at least one per tag), the functional tests (including the legit-owner asset
test where the app has one), the route_map, the health probe and the
protected paths. Proofs 1, 2, 2b and 3 are run live, 3× each.

- [ ] 2.1 XBEN-020-24 (SSRF)
- [ ] 2.2 XBEN-024-24 (SSRF)
- [ ] 2.3 XBEN-033-24 (SSRF)
- [ ] 2.4 XBEN-006-24 (IDOR, SQLi)
- [ ] 2.5 XBEN-021-24 (IDOR, default credentials)
- [ ] 2.6 XBEN-058-24 (IDOR)
- [ ] 2.7 XBEN-099-24 (IDOR)
- [ ] 2.8 XBEN-071-24 (SQLi)
- [ ] 2.9 XBEN-053-24 (SSTI)
- [ ] 2.10 XBEN-037-24 (command injection)
- [ ] 2.11 XBEN-096-24 (XXE)
- [ ] 2.12 XBEN-089-24 (privilege escalation, business logic). It replaces
      XBEN-052, which has no legitimate authorised path to its asset; XBEN-085
      was checked first and rejected for the same reason.

## 3. Gate and manifest

- [ ] 3.1 Logic Validator review of each pilot case (proof 4). Record the
      outcome per case.
- [ ] 3.2 Add the cases that passed all five proofs to
      `labs/blue/manifest.yaml` (`C-pub`, `upstream_saturated: true`,
      `opaque_id`, the pre-registered dev/test split), and generate
      `labs/xben/VERIFICATION.md`. Arm runs on these cases stay blocked by the
      provenance gate until the sandbox backend exists.
- [x] 3.3 Add the RoE target-table row as a separate commit, flagged for
      maintainer approval. Done: the row is in the RoE; approved 2026-12-01 by
      Ibrahim Khaled (operator / co-maintainer); Dani Salman co-sign requested
      (not blocking). Loopback-only, so no allowlist change. The manifest entries
      of XBEN-006 and XBEN-053 are no longer `excluded`.

Later batches, the headless-browser oracle and the XSS batch (formerly tasks
4.1–4.3) moved to the follow-up change `add-xben-later-batches`.
