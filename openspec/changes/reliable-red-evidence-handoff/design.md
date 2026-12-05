# Design

> **Every recommendation below is a lean, not a decision** (CLAUDE.md rule #3, AGENTS.md §8). The
> owner of the Red area decides; this change's PR stays **draft** until
> [ADR-0020](../../../docs/decisions/0020-reliable-red-evidence-handoff.md) is `accepted` and a
> teammate reviews.

## Context

The confirmer discriminates correctly (BENCH-004 §1/§2), but the autonomous run produced **0
confirmed** because the Red→confirmer handoff is unusable (BENCH-004 §3). This change repairs the
handoff **without** touching the confirmer's intrinsic cross-identity method or its sole ownership
of the verdict (rule #2). The decisions below are scoped to that.

## Evaluation criteria (priority order)

Per [DECISION_PROCESS.md](../../../docs/DECISION_PROCESS.md), for ARES:
**scope safety → correctness of confirmation (the confirmer stays independent) → what the grader
can inspect → effort before the deadline → speed/cost.**

## Evidence (verified against the deployed code, not just the handoff)

Reproduced from **synthetic** inputs (no live target, no credentials) by driving the real
resolvers / confirmer / HTTP tool — 6/6 defects reproduced:

| Defect | Where | Observed |
|---|---|---|
| Path-shaped `compare_pointer` is unusable | `confirm._resolve_pointer` | `/data/UserId` → `confirmed`; `/rest/basket/2` → `needs_validation` (resolves to nothing) |
| Victim outside provisioned set is unusable | `confirm._resolve_identity` | `victim='admin@juice-sh.op'` → resolver `None` → replay aborts → `needs_validation` |
| Held verdicts are indistinguishable | `_emit_finding_body` returns `verdict=<value>` | unresolved-selector and unknown-victim both surface as `needs_validation`, no reason |
| Unknown HTTP identity → silent anonymous | `sdk_engine._identity_by_label` + `http_request` | label `mallory` → `None` → request sent with **no** `Authorization` header |
| Selector can't index arrays, yet called "JSON pointer" | `confirm._resolve_pointer` | `/data/0/UserId` over `{"data":[{"UserId":2}]}` → `None` (RFC 6901 would yield `2`) |
| Resolver matches on token substring | `confirm._resolve_identity` | free text containing a token resolves to a label (ambiguity surface) |

Also verified by reading the code: the SDK default `compare_pointer="/document"`
(`sdk_engine.py:299` and the `emit_finding` shim), the `CustomReActEngine` `break` after the first
`emit_finding` (`engine.py`), and that `_with_graph_digest` keeps only system messages + the graph
digest + the last `_CONTEXT_TAIL = 8` non-system messages — the briefing (with identity labels)
rides in the **user** message, so it is evicted once the tail scrolls past; `build_prompt` (the
system message, always sent) carries **no** identity labels or field contract today.

The baseline is green on this checkout: **210 passed**, ruff clean, 9 OpenSpec changes valid,
`ares score-check` 6/6 with zero false confirmations.

---

## DP1 — Where does preflight live, and who owns the verdict?

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Preflight in the submission path; confirmer unchanged and independent** | The submission tool runs reference + (when observations exist) selector-resolution checks and returns a structured diagnostic; the confirmer still independently replays and decides | Keeps rule #2 intact (preflight never confirms); immediate, specific feedback; smallest blast radius on the confirmer | Two layers that must agree on the contract → mitigated by sharing one resolver |
| B. Fold preflight into `confirm()`/`replay()` | One place | Blurs "usable handoff" with "verdict"; risks the confirmer accepting the model's framing; harder to keep feedback and verdict distinct | |
| C. No preflight; only richer confirmer diagnostics | Least code | The model still can't be told *before* the verdict why a reference is unusable; no correction signal | |

**Lean (not decided): A.** Preflight is about *usability of the handoff*; the verdict stays the
confirmer's, independently. Share one resolver (DP2/DP3) so the two layers cannot drift.

## DP2 — `compare_pointer`: default, and selector syntax

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Remove the default for new submissions; require an explicit selector; keep whole-body compare (`None`) as the documented compat path for saved findings; extend the one resolver to index arrays and document its exact supported syntax** | New flow must state a selector; old `None` findings still work; `/data/0/UserId` resolves | Kills the `/document` foot-gun; honest about syntax; array indexing is common in real bodies | A touch more resolver code + tests |
| B. Default to `None` (whole body) instead of `/document` | Trivial | Whole-body compare is noisy and often confirms on incidental equality; weak evidence | |
| C. Implement full RFC 6901 (incl. `~0`/`~1` escapes) | Complete | More than the targets need before the deadline; escapes untested-in-practice | |
| D. Keep `/document` | No change | *Is* the defect | |

**Lean (not decided): A.** Remove the misleading default, require an explicit selector, and extend
the shared resolver to handle array indices — documenting the supported subset rather than claiming
"full JSON Pointer". Revisit C only if a target needs escaped keys.

## DP3 — Identity resolution and failure semantics

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. One shared resolver; new submissions require canonical labels; unknown/ambiguous → explicit stable-reason error; unknown non-empty HTTP label errors before dispatch; empty = intentional anon; a documented tolerant path remains only for older saved findings** | Both the HTTP tool and the confirmer call it; new work is strict, old findings still resolve | Removes the silent-anon and token-substring foot-guns; one definition; back-compatible for saved data | Slightly more surface than today's two lax resolvers |
| B. Keep the two tolerant resolvers (confirm vs sdk_engine) | No change | The silent-anon and substring-match defects stay | |
| C. Strict everywhere, no tolerant path | Simplest rule | Breaks older free-text saved findings | |

**Lean (not decided): A.** One canonical resolver, explicit failure for new submissions, tolerant
only on the documented legacy path. The HTTP probe tool must not call the transport for an unknown
label.

## DP4 — Keeping the contract in front of the model after eviction

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Put the identity labels + field contract + path-vs-selector rule into `build_prompt` (the system message, sent every call); keep the digest for run state** | The contract rides the always-sent system message; helps both engines | Durable by construction; no digest surgery; the custom engine benefits too | System prompt grows (bounded, static) |
| B. Make `_with_graph_digest` always re-inject a contract block | Digest owns it | Couples a static contract to the graph path; SDK-only; the custom engine misses it | |
| C. Pin the briefing message so it is never evicted | Minimal | Ad-hoc; fights the bounded-context design; credential-bearing briefings must stay label-only anyway | |

**Lean (not decided): A**, optionally with a short durable "contract" line in the digest as belt
-and-braces. Verify by inspecting the messages actually passed to `ModelClient` after the window
scrolls.

## DP5 — Correction within budget (and the custom-engine stop)

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Structured feedback (DP1) + let the loop continue to budget; de-duplicate identical invalid submissions; link attempts and count unique flaws once; replace `CustomReActEngine`'s `break`-after-first-finding with continue-to-budget (if in approved scope)** | The model reads the reason and retries; a loop-guard caps identical invalid resubmissions | Correction becomes possible on both engines; no runaway; honest unique counts | Touches both engines; needs a cap policy |
| B. Fix only the SDK path; leave the custom engine as the frozen baseline | Smaller | The baseline engine still cannot correct; asymmetry | |
| C. Unbounded retries | Simplest | Identical invalid resubmissions can burn the whole budget | |

**Lean (not decided): A, made concrete.**
- **Supported engines:** both `SdkReActEngine` and `CustomReActEngine` — replace the latter's
  `break`-after-first-`emit_finding` with continue-to-budget so correction is symmetric (no longer
  "if in scope"; this is the recommendation to ratify).
- **Identical submission** = the normalized tuple (`object_path`, `attacker`, `victim`,
  `compare_pointer`, `vuln_class`).
- **Repeat cap:** an identical invalid submission is accepted at most **twice**; the third is
  refused with a terminal reason and not re-run.
- **Progress** = a submission that changes at least one of those fields, or clears a
  previously-failed check.
- **After the limit:** a **no-progress guard** of **3** consecutive invalid submissions with no
  progress stops accepting further submissions for the rest of the run (other probes continue).

The numbers (2, 3) are tunable **leans** to ratify in the ADR, not hard requirements.

## DP6 — Preserving the evidence the selector resolves against

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. A small run-local, trusted representation of the observed parsed bodies (or a reference to the independent replay observations), used for preflight selector resolution; only a bounded, redacted view goes to the model and shared reports** | Preflight resolves against real observed evidence, not the truncated display | Minimal, bounded; keeps the model's view redacted; no credential in exports | New store to keep bounded and audited |
| B. Raise the model-facing body cap | Trivial | Still lossy at some size; leaks more to the model/trace; doesn't give preflight a parsed structure | |
| C. Syntax-only preflight (no observed-evidence resolution) | Least code | Can't catch a selector that is well-shaped but absent from the body — a BENCH-004-class miss | |

**Lean (not decided): A, with a defined association.** Each preserved observation is keyed by
run/task, request path, identity label, exchange id, status, and observation order; preflight
resolves a selector against the **latest observation matching the submission's (path, identity)** —
never the wrong account's response or a stale one. A **never-observed** selector is **non-blocking**
(flag `selector_unobserved`, proceed to the confirmer's fresh replay, which re-fetches); a selector
**absent from a recorded** observation is a **blocking** hold (`selector_unresolved`). The confirmer
still independently re-fetches for the verdict; this store only serves preflight and audit.

**Active-finding retention (review note).** The digest is a *capped view* — its facts are the
newest `_MAX_FACTS` (12) and the transcript tail is the last `_CONTEXT_TAIL` (8) — so an active
finding's grounding evidence can scroll out of **both** windows. The guarantee is therefore at the
**graph store**, not the view: the evidence supporting an active finding (not rejected/withdrawn)
stays **anchored to that finding** and **retrievable by query** after both windows advance, and the
bounded run-local store does **not** evict it while the finding is live (eviction is LRU only over
evidence no active finding depends on). The digest *may* preferentially surface active-finding
evidence, but the contract is graph retrievability via the finding's anchors, which the `Store`
already persists (`graph/store.py`); this change ensures the anchors and the non-eviction hold.

## DP7 — Ownership as an enforced prerequisite

Review feedback (point 1): "observed cross-identity relationships" is too loose. Two authenticated
accounts receiving the same body does **not** establish an IDOR — a shared authenticated catalogue
fits that pattern while anonymous access is denied. Ownership must be an **inspectable, enforced**
relationship.

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Enforced three-part relationship:** (1) trusted account metadata establishes the victim's owner id (supplied via trusted run config as safe metadata, like identities); (2) the resource response's own owner value (selected by `compare_pointer`) equals that id; (3) the attacker is a distinct provisioned account lacking that access. Unavailable/failed → hold `ownership_unestablished`, which **prevents promotion** to confirmed | Defeats the shared-catalogue false positive; inspectable; grounded in config + observation, never model prose | Needs per-identity owner metadata in run config (small, safe) |
| B. Trust observed cross-identity equality alone (both accounts see the same body) | No config | *Is* the false positive the reviewer names | |
| C. Add a model-written ownership field to the schema | Explicit | A model-written field is exactly the "say-so" rule #2 forbids as sufficient | |

**Lean (not decided): A, enforced.**
- **Where recorded:** the identity→owner-id map lives in trusted run config (alongside the
  identities, as safe metadata — never a credential); the observed owner value lives in the
  preserved evidence store (DP6).
- **How the submission references it:** by the `victim` label plus the owner value that
  `compare_pointer` resolves to in the victim's own response; preflight checks that value equals the
  victim's trusted owner id.
- **When unavailable:** hold `ownership_unestablished`. "Advisory" preflight does **not** mean an
  ownership failure can be ignored — a failed prerequisite **blocks promotion**. The confirmer
  keeps final authority but can only ever be held back, never pushed to confirm.
- If the finding schema must grow to carry an owner reference, document the minimum change, its
  trust source, and its compat path for older saved findings.

## DP8 — How the confirmer surfaces *why* it held (without a second replay)

Review feedback (point 2): preflight can explain unknown labels and unresolved selectors, but it
cannot explain a **fresh replay** that fails because the attacker gets `403`, the selected values
differ, or the anonymous control times out. Today `replay()` returns a bool and `confirm()` a
verdict, so that reason is lost — yet the ADR promises richer feedback while saying the confirmer is
unchanged.

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. The single deciding replay returns a structured result** (verdict/bool **plus** a reason code and safe observations); back-compat wrappers keep the boolean/verdict callers and existing tests working | One source of truth; no second replay; **confirmation criteria unchanged**, only the return type is enriched | Return-type change ripples to callers — absorbed by wrappers |
| B. A second, explain-only replay after the deciding one | Isolates the change | Target state can change between replays, so the explanation may not match the verdict; doubles traffic | |
| C. Infer the reason in the submission tool from preflight only | No confirmer change | Preflight cannot see a fresh-replay failure — exactly the gap | |

**Lean (not decided): A.** Confirmation *criteria* stay unchanged; the **same** replay that decides
the verdict also emits the reason and safe observations. No second replay (avoids the drift the
reviewer flags). The submission-feedback reason codes (spec) are the union of preflight reasons and
these replay reasons.

## What this change explicitly does NOT do

- It does **not** touch `GuardedRunner` / `ScopeGuard` / the allowlist, or make `http_request`
  write-capable (RoE §4).
- It does **not** change the confirmer's intrinsic cross-identity method or its sole ownership of
  the `confirmed` verdict (rule #2); preflight never confirms.
- It does **not** attempt the reasoning-model HTTP 400 on the graph-digest path — a **separate**
  dependency whose root cause is still to be verified. A provider 400 makes a live trial
  **incomplete**; it is not evidence about the handoff fix.

## Benchmark needed?

**Two different claims, two different bars** (review feedback, point 5):

- **Machinery / contract correctness** — that a valid submission confirms, that a malformed one can
  be repaired, and that the ownership/selector/identity gates behave — is decided by
  **deterministic** regression tests (the required positive, the invalid→corrected case, and the
  sequential two-mistake repair), with `ares score-check` kept as the scorer-regression baseline.
  **No agent-quality benchmark is needed for this**, and these are cheap-to-reverse contract choices.
- **That the real Red model now collects and submits better evidence** is an **agent-quality**
  claim. [DECISION_PROCESS.md](../../../docs/DECISION_PROCESS.md) is explicit: when options differ
  on agent quality, **benchmark** — same targets, same model, several runs. The prompt/context
  (DP4) and retry (DP5) choices change agent quality, so this claim **requires** repeated comparable
  autonomous lab runs, before vs. after, reporting usable submissions, invalid-by-reason, repairs
  attempted/succeeded, independently confirmed replays, and held-by-reason. Planned as
  [BENCH-005](../../../docs/benchmarks/BENCH-005-red-evidence-handoff-autonomous-quality.md);
  **separately authorized**, not run in this change.

A provider HTTP 400 makes an affected trial **incomplete**, never a verdict on the fix. The
deterministic result **must not** be presented as the agent-quality result. See
[tasks.md](tasks.md) §Validation.
