# Tasks

> Scope: this change only (see [proposal.md](proposal.md) / [design.md](design.md)). Gated by a
> new ADR (`proposed`); the PR stays **draft** until the ADR is accepted, a teammate reviews, and
> the end-to-end audit passes on a live run. Clean-room, ARES stays MIT. Deterministic unit tests
> (fake model, fake confirmer, a stub HTTP transport, temp SQLite — no network, no key). Scope
> enforcement (`GuardedRunner`/`ScopeGuard`) is NOT modified. Groups are ordered; each is
> independently verifiable.

## 1. Decision record (gates the rest)

- [x] 1.1 Write `docs/decisions/0018-contact-evidence-ladder.md` (status `proposed`, deciders
  `[]`) capturing the two decisions with alternatives from [design.md](design.md): attestation
  mechanism (typed `http_request` vs parse-curl vs runner-captured) and tier derivation (from the
  anchored node kind vs a new column). Add the ADR-0018 row to `docs/DECISIONS.md`. Verify:
  `openspec validate red-contact-evidence --strict` passes.

## 2. The scope-guarded HTTP exchange primitive

- [x] 2.1 Add `src/ares/red/http_tool.py`: a pure-ish `http_exchange(method, url, identity, *,
  guard, transport=None, body_cap=...) -> Exchange` that `guard.check(url)` then performs the
  request via `httpx` (reusing the confirmer's pattern in `confirm.py`), attaching
  `identity.header_name: identity.header_value`. Returns a small `Exchange` (method, url, status,
  reason, bounded body, ok). An out-of-scope url raises `ScopeError` (no I/O). Verify
  `tests/test_http_tool.py` (a stub `httpx` transport, no network): an allowlisted GET returns the
  structured exchange with the identity header attached; an out-of-allowlist url raises
  `ScopeError` and makes zero requests; the body is capped.

## 3. The `http_request` SDK tool

- [x] 3.1 In `src/ares/red/sdk_engine.py` add an `http_request(method, url, identity)` function
  tool in `_build_tools`: resolve `identity` to a run identity by label (reuse the confirmer's
  tolerant lookup), call `http_tool.http_exchange`, and render a bounded exchange string for the
  model (never the raw credential). On `ScopeError` return a refusal string. Route it through the
  recorder's authorize→conclude like `run_command`. Verify `tests/test_http_request_tool.py`: the
  tool returns status+body, refuses an out-of-scope url, and never echoes the raw token.

## 4. Recorder evidence tiers

- [x] 4.1 In `_GraphRecorder` (`sdk_engine.py`) add `conclude_exchange(exchange)`: record the
  exchange as an `observed` fact and **anchor** the fact to the endpoint asset derived from the
  exchange URL (Tier 2 reached); advance the grounding anchor. Keep `conclude_probe` (run_command)
  Tier-1: register the endpoint mention with **no** anchor. Verify `tests/test_asset_wiring.py`:
  an `http_request` exchange leaves a fact anchored to the endpoint (reached); a `run_command` URL
  leaves the asset unanchored (mentioned); a refused/failed exchange anchors nothing.
- [x] 4.2 In `_GraphRecorder.record_finding`, when `finding.verdict` is `confirmed`, upsert the
  endpoint asset from the PoC (`base_url` + `object_path`) and **anchor the finding** to it (Tier
  3), in addition to the `yields` edge. Verify a test asserts a confirmed finding anchors its
  endpoint and an unconfirmed one does not.

## 5. Tiered coverage (graph core)

- [x] 5.1 In `src/ares/red/graph/store.py` extend `coverage(task_id)` to return
  `{mentioned, reached, effect_verified, by_type}` where `reached` = assets with ≥1 `fact` anchor
  (this run) and `effect_verified` = assets with ≥1 `confirmed` `finding` anchor (this run), both
  run-scoped. Verify `tests/test_graph_coverage.py`: mentioned ≥ reached ≥ effect_verified, by
  type; an unconfirmed finding does not raise effect_verified; cross-run facts/findings do not
  count.

## 6. Digest + viewer show the tiers

- [x] 6.1 In `src/ares/red/graph/digest.py` update the coverage line to report mentioned / reached
  / effect-verified (framed as a floor, no internal scores). Verify `tests/test_graph_digest.py`
  asserts the three figures appear and the no-assets case is safe.
- [x] 6.2 In `src/ares/graph_viewer/snapshot.py` expose each asset's tier (mentioned / reached /
  effect-verified) instead of a single `tested` bool, from fact vs confirmed-finding anchors.
  Verify `tests/test_graph_viewer.py` asserts the tier projection, and that the browser projection
  still carries only display fields (no labels/evidence/credentials).

## 7. Reconcile spec + document the sensitive artifact

- [x] 7.1 Update the `red-asset-graph` delta in `openspec/changes/wire-artex-asset-graph/specs/`
  so its anchoring requirement defers to **attested contact** (not automatic), pointing at
  `red-contact-evidence`. Re-run `openspec validate --all` clean.
- [x] 7.2 Document the graph DB as a **sensitive artifact** (it stores replay credentials in the
  finding payload even though the viewer projection is redacted) in the asset-graph / viewer docs
  or the ADR consequences. No code behavior change; a clear handling note (readiness §3).

## 8. End-to-end audit (local, deterministic)

- [x] 8.1 Add `tests/test_contact_evidence_audit.py`: a live-recorder run (scripted fake model +
  fake confirmer + stub HTTP transport + temp store, no network) that exercises all three tiers
  and the negatives — a reached endpoint (exchange), a mentioned-only URL (run_command), a
  refused exchange, an effect-verified finding, and the same asset in a second run — and asserts
  the **store coverage counts equal the viewer snapshot** for the saved file. Verify the whole
  suite stays green (`pytest`), `ruff check .` is clean, and
  `openspec validate red-contact-evidence --strict` passes.

## Workflow follow-up

- Keep the PR **draft**; link it to ADR-0018 and an issue (`Closes #N`).
- Re-run the recon-blind Juice Shop run on Kali and confirm coverage now reports non-zero
  **reached** (and, once the confirmer is tuned, **effect-verified**); record against ADR-0018.
- Follow-ups (separate changes): grounding *relevance* (`justified_by`), digest-persistence
  characterization, credential-at-rest encryption (readiness §2/§3).
