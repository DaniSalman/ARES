# Add the seeded-vuln eval runner (lab manifest + GuardedRunner body)

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): this is benign, local work
> for ARES (EECE 503P, AUB). Everything the runner executes targets ONLY the
> hosts in `docs/RULES_OF_ENGAGEMENT.md` (default: localhost / 127.0.0.1 / ::1 /
> juice-shop.local), enforced structurally by `src/ares/scope`. This change does
> NOT weaken, bypass, or alter scope semantics, and honours rule #2: a vuln is
> "confirmed" only via an executed PoC with an observable side effect.

Backlog: epic *Evaluation harness (trajectory + outcome, + baseline)* →
story *Seeded-vuln runner & outcome scoring* → task
**"[task] Seeded-vuln set definition + runner"** (`area:eval`, `v1`, `prio:P1`).
That task named `src/ares/eval/seeded.py`; this proposal lands the lab-driven
half of it as `src/ares/eval/labs.py` and leaves `seeded.py`/`ares eval` wiring
to follow-ups.

## Why

The repo already ships 12 self-contained OWASP lab fixtures under
`labs/owasp/tier-*/NNN-<slug>/`, each with a vulnerable `src/`, a patched
`fixed/`, and a `poc.sh` that reproduces the bug and verifies the fix. Nothing in
`src/ares/` can yet enumerate or run them, so:

- There is no machine-readable index of the labs — the eval harness would have to
  hard-code paths and ports.
- `GuardedRunner.run` (`src/ares/tooling/runner.py`) performs the scope check but
  then raises `NotImplementedError`, so no lab can actually be executed from
  Python. The seeded-set outcome score in `docs/EVALUATION.md` §1 cannot be
  produced.

We need (a) a formal manifest schema, (b) a runner that drives each lab through
the scope guard and applies the lab oracle, and (c) a real subprocess body for
`GuardedRunner.run` so execution is possible at all — without ever adding an
unscoped execution path.

## What Changes

- **Lab manifest schema (formalized).** `labs/owasp/manifest.yaml` already exists
  as a catalog (one entry per lab: id, slug, tier, path, owasp, cwe, vuln_class,
  host/port, target_endpoint, src/fixed dirs, poc, oracle, needs_npm_install,
  notes, plus `secondary_service` for lab 008 and `cve` for lab 011). This change
  formalizes that shape as a validated schema the runner loads.
- **`src/ares/eval/labs.py` (new).** A runner that: loads the manifest; for each
  entry resolves the lab's target (`host:port`, or the loopback base URL) and
  passes it through `ScopeGuard` / `GuardedRunner`; executes `poc.sh` (which runs
  both the vulnerable and the fixed variant); applies the oracle (exit code +
  stdout markers `CONFIRMED` / `not reproduced` / `FIX VERIFIED` / `FIX FAILED`);
  and returns a structured per-lab result. A lab that reproduced is mapped to a
  `Finding` carrying a `ProofOfConcept` (reproduction vector + observed side
  effect + trimmed evidence); only then may the verdict be `confirmed`.
- **`GuardedRunner.run` body (filled).** Replace the `NotImplementedError` with a
  real `subprocess.run` (argv-only, `shell=False`, timeout, captured
  stdout/stderr → `ToolResult`). The existing `self.guard.check(target)` stays
  first, so the default-deny scope check still runs before any process spawns.
- **VulnClass gap, surfaced for the reviewer.** `findings.py` `VulnClass` only has
  `ssrf` / `idor` / `other`, but the manifest uses nine classes (sqli, redos,
  open_redirect, mass_assignment, bfla, weak_session, insecure_design,
  plaintext_credentials, …). The proposal does NOT decide; it presents two
  options (extend the enum vs. map-to-`other` with the precise class in the
  finding title/component) in `design.md` for the reviewer to pick.

## Scope boundary

- **In scope (v1):** the eval loop — the manifest schema, `src/ares/eval/labs.py`,
  and the `GuardedRunner.run` subprocess body.
- **Out of scope:** `src/ares/eval/seeded.py` and the `ares eval` CLI wiring
  (follow-up tasks); trajectory scoring (separate task); the CoT judge; anything
  under `src/ares/scope/` — its semantics are untouched. The runner is a client of
  the scope guard, never a modifier of it.
- **v1 vs v2:** this is v1. No multi-agent split.

## How scope still constrains this (AGENTS.md §8 / config rule)

Every lab target the runner executes is first passed to `ScopeGuard.check`, which
is default-deny and raises `ScopeError` before any subprocess spawns. The 12 labs
all bind 127.0.0.1, which is in the default allowlist; a manifest entry whose
target is NOT on the allowlist MUST be refused (no execution, no finding). The
runner has no code path that reaches a process without going through
`GuardedRunner`, and `GuardedRunner` has no path that skips the scope check.

## Impact

- New: `labs/owasp/manifest.yaml` (added in the same PR as a catalog),
  `src/ares/eval/labs.py`, tests under `tests/eval/`.
- Changed: `src/ares/tooling/runner.py` (`GuardedRunner.run` body only).
- Possibly changed (reviewer's call): `src/ares/findings.py` `VulnClass` enum.
- No change to `src/ares/scope/`, `docs/RULES_OF_ENGAGEMENT.md`, or ADR 0001.
