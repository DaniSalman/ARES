# Proposal

## Why

The hybrid memory is not yet trustworthy enough to benchmark. A live run fills the asset
inventory but the recorder **registers URL mentions and leaves anchors empty on purpose** —
its own comment: *"leave them unanchored because the runner does not attest which endpoints it
reached"* ([sdk_engine.py](../../../src/ares/red/sdk_engine.py)). So **tested-coverage is always
0** on a real run, and the `red-asset-graph` spec's promise that facts are anchored
automatically is not honoured. The readiness review
([ares-hybrid-readiness.html](../../../docs/research/ares-hybrid-readiness.html) §1) names this
the blocker for the dual-graph claim: *a process exit status and a URL in text cannot establish
that an endpoint was reached.*

The fix is to make an anchor **mean something**, as a graded ladder of evidence:

- **Tier 1 — mentioned:** a URL appeared in a probe → the endpoint is *discovered* (registered),
  **not** anchored, **not** "reached".
- **Tier 2 — reached:** a real request/response **exchange** with the endpoint was recorded →
  the producing fact is anchored to the endpoint; this is what coverage counts as "reached".
- **Tier 3 — effect-verified:** the required observable side effect was verified by the
  confirmer (rule #2) → the confirmed finding is anchored to the endpoint.

## What Changes

- Add a typed **`http_request(method, url, identity)` tool**: it runs through `ScopeGuard` +
  `httpx` (the same scope-checked HTTP path the confirmer already uses), **injects the named
  identity's credential by label** (so the model never handles the raw token — also closing the
  redaction-vs-context tension), and returns a **structured exchange** (status, reason, a bounded
  body). `run_command` stays for shell recon but only ever yields Tier-1 *mentions*.
- The recorder records an `http_request` exchange as an **observed fact anchored to the
  endpoint** (Tier 2). `run_command` URL text still registers the endpoint asset **without** an
  anchor (Tier 1). A refused or failed exchange anchors nothing.
- On a **confirmed** finding, anchor the finding to the endpoint asset (Tier 3). Verdicts remain
  owned solely by the confirmer (rule #2 unchanged).
- **`Store.coverage`** reports the three tiers — `mentioned` (total), `reached` (fact-anchored),
  `effect_verified` (confirmed-finding-anchored), `by_type` — derived from *what is anchored*
  (fact vs confirmed finding), so **no schema column is added**.
- The **digest** and the **graph viewer** show the tiered coverage, and the `red-asset-graph`
  delta spec is reconciled: anchoring is on **attested contact**, not automatic.
- An **end-to-end audit** test drives the live recorder through all three tiers plus the
  negative cases (mention-only, refused, shared asset in a second run) and asserts the store
  counts equal the viewer's snapshot.

Scope enforcement is **unchanged**: `http_request` is gated by `ScopeGuard` before the socket
opens, exactly like the confirmer's HTTP; the allowlist (`RULES_OF_ENGAGEMENT.md`) stays the
one true gate, and no new host is added to it.

### Out of scope (and why)

- **v2 work** — ARTEX planner/worker loop, Intentest five-stage retrieval, the Red↔Blue
  patch-and-retest loop. The readiness review defers these; the SDK stays the v1 engine.
- **Grounding *relevance*** (the model citing which fact justifies a probe, `justified_by`) and
  the **digest-persistence** characterization (readiness §2) — tracked as follow-ups; they
  strengthen claims but are not the coverage blocker.
- **Credential-at-rest encryption** in the graph DB (readiness §3) — documented as a sensitive
  artifact here; encryption is a separate change.

This is **v1** (one Red agent, IDOR / broken access control, one practice app).

## Capabilities

### New Capabilities
- `red-contact-evidence`: how the Red loop earns an anchor — the typed HTTP exchange tool and
  the three-tier evidence ladder (mentioned / reached / effect-verified) that makes asset
  coverage trustworthy.

### Modified Capabilities
<!-- red-asset-graph's anchoring/coverage semantics change, but its spec lives in the
     not-yet-archived wire-artex-asset-graph change (nothing under openspec/specs/ yet), so the
     reconciliation is done as a task that edits that change's delta spec; the authoritative new
     behavior is specified here under red-contact-evidence. -->

## Impact

- **Code:** new `src/ares/red/http_tool.py` (the scope-guarded exchange, reusing the confirmer's
  HTTP primitive); `src/ares/red/sdk_engine.py` (`http_request` tool + recorder: Tier-2 anchor
  on exchange, Tier-3 anchor on confirmed finding, `run_command` stays Tier-1);
  `src/ares/red/graph/store.py` (`coverage` → three tiers; anchor a confirmed finding to its
  asset); `src/ares/red/graph/digest.py` (tiered coverage line);
  `src/ares/graph_viewer/snapshot.py` (expose reached vs effect-verified).
- **Decision record:** a new **ADR (proposed)** records the evidence-ladder + attestation
  mechanism with evaluated alternatives. `docs/DECISIONS.md` updated.
- **Spec reconcile:** the `wire-artex-asset-graph` `red-asset-graph` delta is updated so its
  anchoring requirement defers to attested contact (no more "automatic").
- **Tests:** the typed tool (scope refusal, by-label creds, structured exchange); the recorder
  tiers; `coverage` three-tier; the digest/viewer tiers; and the end-to-end audit (store ==
  viewer across all tiers + negatives). Deterministic — fake model/confirmer, a stub HTTP
  transport, temp SQLite, no network.
- **Scope/security:** no change to `GuardedRunner` / `ScopeGuard` / the allowlist; credentials
  are injected by label and never surfaced to the model or stored unredacted in node text. The
  graph DB remains a sensitive artifact (documented).
