# `labs/cve/` — real-world CVE patch-and-verify remediation cases

Each case under `labs/cve/<slug>/` is a **defensive** remediation exercise: a
known-vulnerable version of a real open-source component is vendored at a pinned
commit, and the component's **own maintainers' fix** is provided as `fix.patch`.
An AI arm's job is to produce that fix; the grader re-runs a proof-of-concept
against a **local** build to confirm the hole is closed and the component still
works. Nothing here attacks any network host — all execution is local
(`127.0.0.1` / in-process), and network is used only for one-time setup
(cloning pinned source, fetching pinned base images / the pinned bundler).

## Why these CVEs

The cases are chosen so the **fix** was published after the eval model's likely
training cutoff, so the model almost certainly has not seen it. Every case is
`exposure_tier: unseen` with a `contamination` tier by fix-commit date
(A ≥ 2026-09-10, B ≥ 2026-07-24, C ≥ 2026-04-24). `split` is `unassigned`:
dev/test split is a later pre-registered, seeded step.

## Case shape

```
<slug>/
  upstream/            vulnerable source at the pinned commit (byte-identical, integrity-hashed), LICENSE preserved
  fixed/   fix.patch   the maintainers' real fix (fixed/ == upstream/ + fix.patch)
  poc.sh               three-state oracle: reproduce on upstream, block on fixed, functional on both, ×REPS
  harness/             build + thin app + poc_target + variants/ + functional/
  REPORT.md            ground truth (root cause, fix, per-class checklist, per-variant rationale) — no flag
  reports/blind.md     arm-facing brief (no root cause / fix)
  reports/full.md      full verification record (toolchain, per-proof ×3 results)
  case.yaml            metadata (incl. upstream_hash, contamination, protected_paths, sinks)
  route_map.yaml  protected_paths.txt  sinks.yaml  NOTICE
```

`manifest.yaml` is the catalog; a case is listed only after it is live-verified
(reproduce on upstream, blocked on fixed, functional green on fixed, each ×3).
This directory is a sibling of `labs/owasp/` and `labs/blue/` and modifies
neither.

See `../owasp/README.md` for the shared OWASP learning labs this follows.
