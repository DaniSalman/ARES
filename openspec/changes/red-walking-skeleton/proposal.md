# Proposal

## Why

ADR-0001 settled that the Red agent is a **custom ReAct loop we own** (not CAI,
not Strix). Nothing of that loop exists yet: `ares run-red` is a `_not_yet` stub,
`RedEngine` is an empty `Protocol`, and `GuardedRunner.run` raises
`NotImplementedError`. Before we can run any of the experiments ADR-0001 defers
(model, loop shape, tool surface, prompt, step budget), we need **one end-to-end
path that actually works**: a model reasons, runs a real shell command against an
authorized target, observes the result, and emits a finding that **code** — not
the model — confirms. This change builds that walking skeleton on the smallest
real target (OWASP Lab 001, IDOR) so every later knob has something to vary and
measure against.

## What Changes

- **New `red-agent` capability**: a minimal single-agent ReAct loop
  (`CustomReActEngine`, behind the existing `RedEngine` seam) with exactly two
  actions — `run_command(cmd)` (explore) and `emit_finding(poc)` (terminal
  proposal) — bounded by a step budget.
- **`run_command` executes real shell** via `GuardedRunner`, which this change
  implements (the subprocess call behind today's `NotImplementedError`). Every
  command is scope-checked against the structural allowlist **before** it spawns.
- **Code-side confirmation (rule #2)**: the agent only *proposes* a structured,
  replayable PoC; the loop confirms it by **re-executing** the PoC and evaluating
  a **cross-identity assertion** ("object X fetched as attacker A returned
  victim B's object"). No assertion pass ⇒ the finding is `needs_validation`,
  never `confirmed`. This unifies backlog #57 (replayable PoC), #25 (cross-identity
  IDOR proof), and #22 (confirmation rule).
- **Observable outputs**: a `Finding` (schema-validated) plus a per-step
  `trace.jsonl` (thought / command / observation) — the artifact trajectory
  scoring reads later.
- **`ares run-red --target lab001`** wired to run the loop against Lab 001 on
  `127.0.0.1:4001`, inside the isolated Kali VM (ADR-0012).

### Explicitly out of scope

| Deferred to | What |
|---|---|
| Next change (ADR-0005) | the tool **container** + no-egress network; this skeleton runs in the isolated Kali VM (ADR-0012) instead |
| Later measured changes (BENCH-001) | **all experiments** — model, loop shape, tool surface, prompt, step budget are provisional defaults here, not decided |
| Later capabilities | SSRF, OWASP Juice Shop as a target, the multi-round **orchestrator** (ADR-0011), and the **Blue** agent |

**v1 vs v2.** This is a **v1** slice (one Red agent, one internal loop, one
exploit class — IDOR — against one deliberately vulnerable practice app). No
multi-agent split (v2).

### How scope stays enforced (this change touches Red's tool access)

`run_command` reaches the shell **only** through `GuardedRunner`, which calls
`ScopeGuard.check(target)` (default-deny, exact-host match, no DNS resolution)
before spawning. The allowlist (`docs/RULES_OF_ENGAGEMENT.md`) is unchanged: the
only authorized target is `127.0.0.1`, and every command declares the target it
intends to hit and is refused before execution if that target is out of scope.

**Containment (honest):** the skeleton runs inside an **isolated Kali VM**
([ADR-0012](../../../docs/decisions/0012-red-execution-environment.md), accepted)
on NAT — the agent reaches the hosted model and the localhost target, and VM
**snapshots** make any mess instantly revertible (blast-radius containment). NAT
leaves outbound internet open, so a raw shell command is **not yet fully walled**:
the in-code declared-target `ScopeGuard` + command logging are the interim gates,
and the **complete egress wall** (allow only the model API + the target, via an
outbound firewall allowlist or the ADR-0005 container) is the *more guard checks*
deferred to later per the accepted ADR-0012. design.md (D3 / Risks) carries the
detail.

## Capabilities

### New Capabilities

- `red-agent`: the autonomous attacker — how ARES reasons about an authorized
  target, drives scope-guarded tools, records an inspectable trajectory, and
  turns an executed exploit into a code-confirmed, replayable finding. This
  change introduces its walking skeleton; later changes extend it (container,
  escalation, richer tool surface) without redefining the boundary.

### Modified Capabilities

<!-- None. No existing spec changes its requirements. -->

## Impact

- **Code**: `src/ares/red/engine.py` (new `CustomReActEngine` impl + a LiteLLM
  client seam), `src/ares/tooling/runner.py` (implement `GuardedRunner.run`),
  `src/ares/findings.py` (a machine-replayable PoC representation — design.md
  weighs extend-vs-new), `src/ares/cli.py` (`run-red` wired), and a new trace
  writer. New dependency: `litellm`.
- **Target**: `labs/owasp/tier-4-endpoint-stubs/001-broken-access-control-idor`
  (used as-is; no lab change).
- **Decisions**: realizes ADR-0001 and ADR-0005, and runs in the Kali VM per the
  accepted ADR-0012; advances the logged open sub-decision "structured PoC +
  `replay()` contract" (#57, #50).
- **Config reconciled (done, 2026-11-22):** `openspec/config.yaml`'s stale CAI
  mandate was removed and now cites ADR-0001 (custom ReAct over LiteLLM; do not
  reintroduce `cai-framework`) — handled separately on Dani's instruction, not as
  part of this change's implementation.
