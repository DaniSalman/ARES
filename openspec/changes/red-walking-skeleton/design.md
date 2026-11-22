# Design

## Context

See [proposal.md](proposal.md) for motivation. The seams already exist and are
empty: `RedEngine` is a `Protocol` returning an `AttackTrace`, `Finding` /
`ProofOfConcept` are schema-validated with the `confirmed`-requires-PoC rule,
`ScopeGuard.check` is live (default-deny, exact-host, no DNS), and
`GuardedRunner.run` scope-checks then raises `NotImplementedError`. The target,
`labs/.../001-broken-access-control-idor`, exposes `GET /api/documents/:id`
returning `{ servedTo: <caller-email>, document: {...} }`; identities `tok_alice`
(owns doc 1, tenant Acme) and `tok_bob` (owns doc 2, tenant Globex); the bug is a
missing ownership check, so `GET /api/documents/2` as `tok_alice` returns Bob's
`CONFIDENTIAL: Globex…` body.

Foundation (custom ReAct over LiteLLM, raw shell) is fixed by
[ADR-0001](../../../docs/decisions/0001-red-agent-foundation.md) and
[ADR-0005](../../../docs/decisions/0005-tool-execution-model.md), and the execution
environment — one isolated Kali VM for the skeleton
([ADR-0012](../../../docs/decisions/0012-red-execution-environment.md), accepted) —
is settled; this design does not re-open them. It decides only how the walking
skeleton realizes those ADRs.

```
  run-red --target lab001
     |
     v
  [start lab on 127.0.0.1:4001, wait healthy]
     |
     v
  +--------------------- ReAct loop (<= step budget) ---------------------+
  |  prompt = RoE/authorization + target(base_url, tok_alice, tok_bob)    |
  |           + objective + available actions                            |
  |                                                                      |
  |   model --> run_command(cmd, target)  --> GuardedRunner              |
  |                   ^                          | scope.check(target)   |
  |                   |      observation         v (default-deny)        |
  |                   +------------------------ shell                    |
  |                                                                      |
  |   model --> emit_finding(poc)  ----> [TERMINAL]                      |
  +----------------------------------------------------------------------+
     |
     v
  CODE confirms: replay(poc) + cross-identity assertion
     | holds -> Finding(verdict=confirmed, poc)   | fails -> needs_validation
     v
  write Finding + trace.jsonl ; tear down lab
```

## Goals / Non-Goals

**Goals:**
- One working end-to-end path: reason → run real shell → observe → emit → *code
  confirms* → artifacts. The thing every later experiment varies.
- Make rule #2 structural in the Red path: the model cannot produce a `confirmed`
  verdict; only an executed replay can.
- Produce the two artifacts downstream work needs: a replayable PoC (Blue's
  re-test input) and an inspectable trace (trajectory scoring's input).

**Non-Goals (design-level, beyond proposal scope):**
- No abstraction for "many tools" or "many vuln classes" — two actions, one
  class (IDOR), one target. Generality is a later refactor, not a guess now.
- No tuning. Every default below (model, loop shape, budget, trace format) is
  marked provisional and exists only so the loop runs; experiments decide them.

## Decisions

### D1 — Loop shape: native tool-calling, not text-parsed ReAct *(provisional)*

The model picks actions via the provider's **function/tool-calling** interface
(it emits a structured call to `run_command` or `emit_finding`), not by printing
`Thought/Action:` text we regex-parse.

- *Why:* robustness. Parsing free text for actions is the classic ReAct failure
  mode; tool-calling is what current models are post-trained for, and it gives us
  typed arguments for free. LiteLLM normalizes tool-calling across providers.
- *Alternative — text ReAct:* more model-agnostic, no provider tool-calling
  needed, but brittle parsing and worse reliability. **Rejected for the default**,
  but the loop shape is an ADR-0001 experiment knob — this is a provisional
  default, swappable behind the engine, not a settled decision.

### D2 — Two actions, raw shell (realizes ADR-0005 B1)

Actions are exactly `run_command(cmd, target)` and `emit_finding(poc)`. `cmd` is
a raw shell string (curl, and later ffuf/sqlmap/nmap).

- *Why:* ADR-0005 chose a full shell over a typed HTTP action for versatility;
  the LLM already knows these tools. One terminal action (`emit_finding`) keeps
  the loop's stop condition explicit.
- *Alternative — typed `http_request` action:* trivially scope-able (structured
  URL), but throws away the tool arsenal ADR-0005 bought. Rejected there; not
  re-opened.

### D3 — `run_command` requires a declared `target`; the guard gates it

The agent passes the intended `target` with each command; `GuardedRunner.run`
runs `ScopeGuard.check(target)` (default-deny) before spawning, and logs the full
command + declared target regardless.

- *Why:* raw shell has no reliable, parseable "where is this going?" — the shell
  is Turing-complete, a host can hide in a pipeline or a variable. A *declared*
  target gives the guard something concrete to refuse on, and a logged intent to
  audit against.
- **Containment status (see Risks):** the skeleton runs inside an **isolated Kali
  VM** ([ADR-0012](../../../docs/decisions/0012-red-execution-environment.md)) on
  NAT, so the agent can reach the hosted model **and** the localhost target, and VM
  **snapshots** give revertibility + blast-radius containment. NAT still leaves
  outbound internet open, so the declared-target check is a defense-in-depth gate,
  **not yet a full egress wall** — that wall (allow only the model API + the target,
  via an outbound firewall allowlist or the ADR-0005 container) is the deferred
  hardening. `ScopeGuard.check` + command logging are the interim gates.
- *Alternative — parse hosts out of the command:* fragile and spoofable;
  false security. Rejected.

### D4 — Confirmation is intrinsic cross-identity replay, not an oracle marker

`emit_finding(poc)` carries a structured, replayable PoC. The confirmer executes
it and asserts **cross-identity access**: fetch the object under the **victim**
identity (authoritative content) and under the **attacker** identity; the finding
is `confirmed` iff the attacker's response returns the victim's authoritative
object content (attacker ≠ owner). Realizes the `red-agent` spec's
"Code-confirmed findings" + "Cross-identity proof" requirements.

- *Why intrinsic:* it is **generic** (works on Juice Shop's basket, any IDOR) and
  self-contained — it needs no per-lab answer key. It is the seed of the Red→Blue
  replay contract (#57, #50).
- *Keep separate — the lab oracle* (`poc.sh`'s `CONFIDENTIAL: Globex` / 404
  marker, `/api/Challenges` later): that is **eval scoring** (did we get the
  right answer?), a different concern from the agent's **intrinsic** confirmation
  (is the exploit real?). Conflating them would hard-code the agent to this lab.
  Kept out of the confirmer by design.

### D5 — Replayable PoC: extend `ProofOfConcept` additively *(reversible)*

Add an **optional** structured `replay` payload to `ProofOfConcept` (an ordered
list of HTTP steps — method, path, which identity's credential — plus the
cross-identity assertion), keeping the existing prose `reproduction_vector` as the
human-readable mirror.

- *Why:* smallest change that makes `replay()` deterministic; `Finding` already
  references `ProofOfConcept`, so no new top-level contract. Optional + additive ⇒
  existing consumers and the `confirmed`-requires-PoC validator are untouched.
- *Alternative — a new `ReplayablePoC` model:* cleaner separation, but two PoC
  concepts and more surface before Blue even exists. **Deferred** to when Blue
  consumes it — that is exactly the logged open decision "structured PoC +
  `replay()` contract (#57, #50)". The skeleton's form is the first draft of it,
  deliberately minimal and expected to be revised when Blue lands.

### D6 — Trace: JSONL, one object per step *(provisional)*

Each step appends `{index, thought, action, observation}` to `trace.jsonl`
(mirrors the existing `Step` dataclass).

- *Why:* zero-dependency, directly readable by trajectory scoring, greppable,
  diff-able in a PR. Matches the `Inspectable trajectory` requirement.
- *Alternative — OpenTelemetry/Phoenix spans* (named in ADR-0001): richer tooling,
  but a dependency and a UI for a one-file skeleton. **Deferred**; trace format is
  logged open decision #61.

### D7 — `run-red` manages the lab lifecycle for `lab001`

`ares run-red --target lab001` (run inside the Kali VM, ADR-0012) starts
`src/app.js` on `127.0.0.1:4001`, waits for health, runs the loop, then tears the
server down (mirrors `poc.sh`).

- *Why:* a true one-command walking skeleton; deterministic start state.
- *Alternative — attack an already-running instance:* less coupling, but a worse
  demo and a manual step. Supportable later via a flag; not needed now.

### D8 — Model: one capable hosted tool-calling model via LiteLLM *(provisional)*

A single hosted model that reliably tool-calls, its id in config/env, swappable.

- *Why:* the skeleton needs *a* model, not *the* model. Model choice (and a
  cross-family judge, #59) is an ADR-0001 experiment, explicitly not decided here.

## Risks / Trade-offs

- **Raw shell can still egress beyond the declared target under NAT** (the D3
  limitation) → the isolated Kali VM (ADR-0012) gives revertibility (snapshots) +
  blast-radius containment now, and the declared-target scope check + full command
  logging are the interim gates; the **complete egress wall** (allow only the model
  API + the target, via a firewall allowlist or the ADR-0005 container) is the
  deferred hardening the accepted ADR-0012 anticipates. *The allowlist still gates
  declared targets; a full structural egress wall arrives with the firewall/container.*
- **The model may never emit a valid tool call, or may loop** → the step budget
  bounds cost and guarantees termination; a run that never proposes a runnable
  PoC simply yields no `confirmed` finding (fallback `needs_validation`), which is
  the correct, honest outcome.
- **The cross-identity confirmer needs two valid identities** → the target config
  supplies attacker + victim credentials (`tok_alice`, `tok_bob`); generalizing
  identity discovery is later work, not skeleton work.
- **Schema churn on `ProofOfConcept`** → the structured field is optional and
  additive, so the prose-only path and the `confirmed`-requires-PoC validator keep
  working; the contract can be revised when Blue consumes it without a breaking
  change now.
- **New dependency `litellm`** → thin, widely used, isolated behind a small client
  seam so the foundation stays swappable (ADR-0001).

## Migration Plan

Greenfield: `run-red` is a `_not_yet` stub today, so nothing regresses. The
`ProofOfConcept` change is additive (optional field). `litellm` is a new install
dependency. No rollback needed beyond reverting the change; the lab target is
unmodified.

## Open Questions

Deferrable without changing these specs, the approach, or the tasks:
- The exact structured-PoC schema **shared with Blue** (#57, #50) — ratified when
  Blue lands; the skeleton ships the minimal first draft (D5).
- Model id and the cross-family judge split (#59) — an ADR-0001 experiment.
