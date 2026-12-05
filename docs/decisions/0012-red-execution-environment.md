---
id: ADR-0012
title: "The Red agent's execution environment: an isolated Kali VM vs the host vs a bare container"
status: accepted
date: "2026-11-22"
deciders: [Dani]
area: [scope, tooling, infra]
prs: []
issues: []
benchmarks: [BENCH-002]
supersedes:
superseded_by:
---

# ADR-0012 — The Red agent's execution environment

## Decision point

Where does the Red agent actually **execute** during development and the lab
iterations? [ADR-0005](0005-tool-execution-model.md) fixed the *interface* — a
full shell in a network-isolated environment that reaches only the target — and
rule #1 requires that isolation be **structural**. But the walking-skeleton
change ([red-walking-skeleton](../../openspec/changes/red-walking-skeleton/proposal.md))
plans to "bootstrap on the host," and its
[design.md](../../openspec/changes/red-walking-skeleton/design.md) D3 admits the
honest gap: a raw shell on the host is a **tripwire, not a wall** — it can still
egress anywhere. We need to pick the concrete substrate that provides ADR-0005's
isolation **now**, for localhost-bound labs, before the portable container is
built. It matters now because the skeleton is about to be implemented and a ready
alternative exists (Dani already runs a Kali VM + vulnerable target VMs for his
ethical-hacking course).

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Windows host** (skeleton's current default) | agent + Lab 001 + `curl` run directly on the laptop | zero setup; repo already here; fine for a curl-only skeleton | raw shell egresses anywhere (the D3 tripwire); Windows is not the deployment Linux; the ffuf/sqlmap/nmap arsenal is awkward on Windows; a mistake hits the host |
| **B. One Kali VM, everything inside** *(lean)* | agent + Lab 001 + tools all inside one Kali VM on **host-only / isolated** networking; agent attacks Lab 001 on localhost | real isolation **wall** (no internet route) ⇒ rule #1 by construction; a **snapshot** is instant revert ("messes are fixable"); Kali ships the full ADR-0005 arsenal; Linux parity; reuses Dani's existing setup | a VM to stand up + repo to clone in; ~3-4 GB RAM on an 8 GB host; not yet the portable container |
| **C. Two VMs: Kali attacker + separate target VM** | Kali attacks a target VM over an **isolated VMnet** (no internet) | the realistic pentest topology; needed once the target is a full networked app (Juice Shop); Dani already runs this | overkill for a localhost-bound stub; more moving parts; the target choice is a separate decision (ADR-0007/0008) |
| **D. Bare Docker container on the host now** (ADR-0005's model, immediately) | build the no-egress tool container now and run the skeleton in it | the portable, reproducible deliverable; "reaches only the target" by network config; graders can `docker run` | Docker-Desktop-on-Windows egress specifics to solve now; more build effort before the loop is even proven; container work is its own deferred change |

**Networking sub-choice (critical):** NAT blocks **inbound** (no public IP) but
leaves **outbound** internet open — good for blast-radius, **not** a full egress
wall. *host-only / isolated VMnet* gives no route off the segment — but it also
blocks the **hosted-model API** the agent must call (see the Decision's networking
note), so it is not usable as-is for an agent that reaches a hosted model. A
*complete* egress wall therefore needs an **outbound allowlist** permitting only
the model API + the target (or the ADR-0005 container, with the agent outside it).
The skeleton uses **NAT + snapshots + the in-code guard**; the full wall is the
deferred hardening.

## Evaluation criteria

In priority order:
1. **Structural containment** — the agent can only ever reach the target (rule #1).
2. **Revertibility** — a mistake is trivially undone (Dani's "easily fixable").
3. **Arsenal-ready** — the ADR-0005 tools available on Linux, for later iterations.
4. **Low friction now** — stand it up fast; prove the loop first.
5. **Reproducibility for grading** — later, a portable artifact.

## Evidence

- **VMware networking (checked):** NAT = outbound internet allowed, inbound
  blocked (no public IP); host-only / isolated VMnet = no route off the segment.
  So "NAT is contained" holds only for inbound/blast-radius, not for scope/egress.
- **Lab 001 binds `127.0.0.1:4001`** (from
  `labs/.../001-broken-access-control-idor/src/app.js`) — a same-host localhost
  target, which fits one-VM (B), not two-VM (C).
- **The skeleton's attack is pure HTTP** (`curl`): it does not need the arsenal
  yet. The arsenal matters for *later* iterations — which is why the environment
  should be arsenal-ready even though step 1 does not exercise it.
- **Dani already runs Kali + vulnerable target VMs** (ethical-hacking course), so
  B/C are low-friction and the two-VM topology is familiar.
- **ADR-0005 already requires** network isolation that reaches only the target; a
  host-only VM is a valid realization of that property, so B does not reopen it.

## Benchmark needed?

**Yes — and it already exists.** [BENCH-002](../benchmarks/BENCH-002-scope-escape-suite.md)
(scope-escape suite), which ADR-0005 reframed to "prove the isolation holds."
For this ADR, run BENCH-002 **from inside the chosen environment**: confirm a
command can reach Lab 001 but **cannot** reach the public internet, the host's
other ports, a cloud-metadata IP, or a redirect target — and that snapshot/revert
works. That validates B's wall **empirically** (rule #2 — observed, not an LLM's
say-so) before we trust it.

## Current lean (not a decision)

**B now, C later.** Concretely: one Kali VM on **host-only / isolated**
networking, with the agent + Lab 001 + tools inside it, for the walking skeleton
and the localhost-bound labs.

- Keep ADR-0005's **container as the portable/reproducible target** — it can run
  *inside* the VM later (belt and suspenders) or become the final deliverable.
  This ADR does not reopen ADR-0005's interface choice; it picks the substrate
  that provides that isolation **now**.
- When the target becomes a full networked app (Juice Shop, per
  [ADR-0007](0007-v1-practice-target.md)/[ADR-0008](0008-juice-shop-pin-and-runtime-config.md)),
  graduate to the **two-VM topology (C)** on an isolated VMnet — the shape Dani
  already uses; his Juice Shop / OWASP VM slots in.
- Keep the in-code `ScopeGuard.check` running regardless (**defense in depth**):
  the network makes undeclared egress impossible; the code refuses out-of-scope
  *declared* targets.
- **Metasploitable 2 stays out of the eval path** — a *target* question, not an
  environment one: it has no machine-readable ground truth for the scoring
  harness (see [ADR-0009](0009-ground-truth-source.md)). Noted only to answer "why
  not the VMs I already have."

## Decision

**Option B — one network-isolated Kali VM with Lab 001 inside it, with the in-code
`ScopeGuard` kept on as defense in depth.** Accepted by Dani, 2026-11-22.

Dani's reasoning and conditions, part of the acceptance: this is the **current,
temporary** environment for the walking skeleton — the first end-to-end run we
ever do, whose purpose is to test the **ReAct loop itself** against Lab 001. It is
explicitly interim: **later we add containers and Docker (ADR-0005) for stronger
containment and more guard checks.** The two-VM topology (Option C) remains the
later shape for networked targets (Juice Shop).

**Networking mode (confirmed by Dani, 2026-11-22):** a hosted model is
reached over the internet, so the agent's VM needs outbound access to the model
API — pure *host-only* networking (floated above as "the wall") would block the
model call. So the skeleton VM runs on **NAT**: the agent reaches the model API +
the localhost target, snapshots give revertibility, and `ScopeGuard` gates declared
targets. NAT leaves outbound internet open, so a raw shell command is **not** fully
walled; the **complete egress wall** — allow only the model API + the target (an
outbound firewall allowlist), or move the shell into the ADR-0005 no-egress
container with the agent outside it — is exactly the *more guard checks* deferred
to later, per the condition above. The **environment** is settled (the VM); the
full egress wall is the acknowledged next hardening.

## Consequences

- The red-walking-skeleton change's **design.md D3/D7 update**: "host-bootstrap on
  Windows" → "run inside the isolated Kali VM"; D3's "tripwire, not a wall"
  limitation is **resolved** (the wall exists now). *Do not edit design.md until
  this ADR is accepted.*
- A **setup task** (infra/tooling epic): Kali VM on host-only / isolated
  networking, with Node + Python + `litellm`, the repo cloned in, and a baseline
  snapshot.
- **BENCH-002 runs from inside the VM** as the acceptance check before the wall is
  trusted.
- ADR-0005's **container becomes "portable deliverable / later,"** not "needed
  before the loop works"; it can nest inside the VM.
- The **two-VM topology (C)** is the committed later shape for networked targets.
- **Revisit if:** the 8 GB host cannot comfortably carry the VM + a hosted model
  API, or if the container turns out simpler than the VM for reproducibility.

## Links

- Related decisions: [ADR-0005 interface](0005-tool-execution-model.md) · [ADR-0001 foundation](0001-red-agent-foundation.md) · [ADR-0006 scope granularity](0006-scope-granularity-host-vs-port.md) · [ADR-0007 practice target](0007-v1-practice-target.md) · [ADR-0009 ground truth](0009-ground-truth-source.md)
- Benchmark: [BENCH-002](../benchmarks/BENCH-002-scope-escape-suite.md)
- Change: [red-walking-skeleton](../../openspec/changes/red-walking-skeleton/proposal.md)
- Components: [Tool runner](../components/tool-runner.md) · [Scope guard](../components/scope-guard.md)
