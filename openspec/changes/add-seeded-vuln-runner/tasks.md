# Tasks — add-seeded-vuln-runner

> Restate authorization + scope at the top of any agent session that picks these
> up (AGENTS.md §8). Nothing here weakens `src/ares/scope/`.

## 1. Manifest schema
- [x] 1.1 Formalize the `labs/owasp/manifest.yaml` schema (one entry per lab:
      `id`, `slug`, `tier`, `tier_dir`, `path`, `title`, `owasp`, `cwe[]`,
      `vuln_class`, `host`, `port`, `target_endpoint`, `src_dir`, `fixed_dir`,
      `poc`, `oracle`, `needs_npm_install`, `notes`; optional `cve`,
      `secondary_service`). Allow `host`/`port`/`target_endpoint` to be null for
      CLI-only labs (lab 011).
- [x] 1.2 Add a loader + validation (pydantic model) that rejects a manifest with
      a missing required field or an unknown `vuln_class`.
- [x] 1.3 Assert the manifest is consistent with the tree: every `path` exists and
      contains `src_dir/`, `fixed_dir/`, and `poc`.

## 2. GuardedRunner subprocess body
- [x] 2.1 Replace the `NotImplementedError` in `GuardedRunner.run` with a real
      `subprocess.Popen` (argv list, `shell=False`, captured stdout/stderr,
      `text=True`, own process group, sanitised env, honoring `timeout`)
      returning a populated `ToolResult`.
- [x] 2.2 Keep `self.guard.check(target)` as the first statement; add a test that a
      target outside the allowlist raises `ScopeError` and spawns no process.
- [x] 2.3 Map subprocess timeout to a `ToolResult` (or a typed timeout error), not
      an unhandled exception.

## 3. Lab runner (`src/ares/eval/labs.py`)
- [x] 3.1 Load + validate the manifest (task 1).
- [x] 3.2 For each lab, resolve its target and call `ScopeGuard.check` /
      `GuardedRunner`; refuse (skip, record a `rejected`/error result) any entry
      whose target is not on the allowlist.
- [x] 3.3 Execute the lab's `poc.sh` via `GuardedRunner` and capture
      exit code + stdout/stderr.
- [x] 3.4 Apply the oracle: exit 0 AND a `CONFIRMED` marker AND a `FIX VERIFIED`
      marker ⇒ reproduced+fixed; otherwise not confirmed. Tolerate lab 011's
      `ReDoS CONFIRMED` / `inconclusive` wording.
- [x] 3.5 Build a `Finding` + `ProofOfConcept` for each reproduced lab
      (`reproduction_vector` from `target_endpoint`/poc, `observed_side_effect`
      from the marker line, `raw_evidence` = trimmed stdout). Only a reproduced
      lab gets `verdict=confirmed`.
- [x] 3.6 Return a structured `LabRunResult` list (per-lab: id, verdict, finding,
      raw oracle evidence) + an aggregate (`reproduced X/Y, confirmed X/Y`).

## 4. VulnClass decision (reviewer)
- [x] 4.1 Reviewer picks: extend `VulnClass` enum with the nine manifest classes,
      OR map manifest `vuln_class` → `VulnClass.OTHER` and keep the precise class
      in the finding `title`/`component`. Record the decision in `design.md`.
- [x] 4.2 Implement the chosen mapping in `labs.py`.

## 5. Tests
- [x] 5.1 Manifest loads, validates, and is consistent with the 12-lab tree.
- [x] 5.2 Oracle parser unit tests (confirmed / not-reproduced / fix-failed /
      011-variant inputs) with no subprocess.
- [x] 5.3 Out-of-allowlist manifest entry is refused with `ScopeError` and no
      process spawn (monkeypatched allowlist).
- [x] 5.4 (Opt-in / CI-gated) end-to-end: running the runner over the manifest
      yields 12 confirmed `Finding`s, each with a `ProofOfConcept`.
