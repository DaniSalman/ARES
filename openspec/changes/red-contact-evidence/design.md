# Design

## Context

See [proposal.md — Why](proposal.md) and the readiness review
([ares-hybrid-readiness.html](../../../docs/research/ares-hybrid-readiness.html)). The confirmer
already owns a scope-checked HTTP primitive — `confirm._http_get_json` does
`ScopeGuard().check(base_url)` then `httpx.get` with an identity header
([confirm.py](../../../src/ares/red/confirm.py)) — and the recorder already splits a probe into
`authorize_probe` (grounding gate) → execute → `conclude_probe`
([sdk_engine.py](../../../src/ares/red/sdk_engine.py)). This change adds a *second* probe path
(an HTTP exchange) alongside `run_command`, and makes anchoring/coverage graded.

## Goals / Non-Goals

**Goals.** Make an anchor mean "an exchange was recorded" (Tier 2) and a confirmed-finding anchor
mean "the effect was verified" (Tier 3); keep a shell URL mention at Tier 1; report the three
tiers; reuse the confirmer's scope-checked HTTP; inject credentials by label.

**Non-Goals (design-level).** No new scope authority (reuse `ScopeGuard`). No schema column for
tiers (derive them). No change to the confirmer's verdict ownership. No forcing: `run_command`
still works; it simply never earns a "reached".

## Decisions

### Decision 1 — Attestation mechanism: a typed `http_request` tool (chosen)

The user defined the evidence, not a mechanism: *"a URL was mentioned, an exchange with that
endpoint was recorded, and the required effect was verified."* Recording an *exchange*
trustworthily requires the real request+response.

- **A. Typed `http_request(method, url, identity)` tool (CHOSEN)** — runs through `ScopeGuard` +
  `httpx` (the confirmer's exact path), returns a structured exchange, injects the credential by
  label. Pros: the recorded exchange is ground truth; scope-checkable at the exact URL;
  credentials never reach the model (closes the redaction-vs-context tension); the same exchange
  feeds Tier-3 confirmation. Cons: a new tool; the agent must use it (not curl) to earn a reached.
- **B. Parse `curl -i` output** — anchor when the shell observation contains an HTTP status line.
  Rejected: relies on the agent remembering `-i`, and parsing arbitrary stdout is exactly the
  "URL-in-text" unreliability the review rejects.
- **C. Runner-captured response** — intercept HTTP inside `GuardedRunner`. Rejected for v1: the
  runner is a shell executor; teaching it to reliably reconstruct an HTTP exchange is more
  infrastructure than a typed client that already exists in the confirmer.

### Decision 2 — Tiers are derived from what is anchored, not a new column (chosen)

- **A. Derive (CHOSEN).** `mentioned` = assets in `asset_tasks`; `reached` = assets with a
  `fact` anchor (this run); `effect_verified` = assets with a `confirmed` `finding` anchor (this
  run). The existing `exploration_anchors(node_id, asset_id)` table already carries this — the
  node's kind/verdict *is* the tier. No migration, and it stays consistent with run-scoping.
- **B. Add an `evidence` column to anchors.** Rejected: redundant with the node kind, and a
  second source of truth to keep in sync.

So the only writes are: anchor a **fact** to its endpoint on a recorded exchange, and anchor a
**confirmed finding** to its endpoint. `run_command` keeps registering mentions with no anchor.

### Decision 3 — `http_request` uses `ScopeGuard` + `httpx` directly, not `GuardedRunner`

The confirmer already does this (`_http_get_json`); `GuardedRunner` is the *shell* executor. The
HTTP tool reuses/extends the confirmer's primitive into a general method, so there is one
scope-checked HTTP implementation, not two. A refusal (`ScopeError`) returns a refusal string and
records nothing — mirroring `run_command`'s refusal.

### Decision 4 — Bounded, redacted evidence

The structured exchange stored as fact evidence is **bounded** (status + a capped body slice) and
run through the existing secret redaction, so a large or credential-bearing response never bloats
or leaks the graph. The raw response is returned to the model only in bounded form.

## Risks / Trade-offs

- **Agent probes with `curl` instead of `http_request`** → it earns only Tier-1 mentions, so
  coverage under-counts "reached". Mitigation: the tool description tells the model to use
  `http_request` to probe endpoints; `run_command` is for shell recon. Under-counting is the safe
  failure (never an over-claim).
- **A mention and a later exchange for the same endpoint** → idempotent upsert means one asset;
  the exchange adds the anchor. Correct by construction.
- **Effect-verified without a reached** (a confirmed finding on an endpoint never exchanged via
  the tool) → the confirmer itself performed exchanges, so anchoring the finding is still
  truthful; coverage enforces `effect_verified ≤ reached` by also anchoring a fact for the
  confirmer's exchange, or by reporting effect_verified independently. We report the three counts
  independently and assert `reached ≥ effect_verified` holds because a confirmed finding's
  endpoint is also anchored as reached.

## Migration Plan

Additive: no schema migration, no dependency (httpx already used by the confirmer). Rollback =
revert; runs go back to mention-only assets. PR stays **draft** until the ADR is accepted, a
teammate reviews, and the end-to-end audit passes on a live run.

## Open Questions

- **(Resolved by review hardening.)** `http_request` is **read-only by default**
  (GET/HEAD/OPTIONS); a write method is refused before any I/O (`allow_writes` opt-in reserved for
  a resettable/owned target, per engagement), per RoE §4.

## Review hardening (2026-11-30)

- **`reached` is fact-anchored only** (matches the spec); when the confirmer verifies an endpoint
  the recorder writes a reached fact too, so `effect_verified ⊆ reached` holds.
- **Confirmer negative control:** an unauthenticated request must NOT return the victim's object,
  or the resource is public and the match proves nothing — closing a false Tier-3 / solve-rate
  inflation (a shared public object no longer confirms).
- **Label-only briefing:** the CLI names identities by label and points the agent at
  `http_request(identity=<label>)`; no raw token reaches the model.
