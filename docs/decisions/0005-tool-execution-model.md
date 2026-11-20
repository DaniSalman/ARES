---
id: ADR-0005
title: "The Red agent's interface to the target: full shell in an isolated container"
status: accepted
date: "2026-11-20"
deciders: [Dani]
area: [scope, tooling, red]
prs: [47]
issues: [8, 10, 60]
benchmarks: [BENCH-002]
supersedes:
superseded_by:
---

# ADR-0005 — The Red agent's interface to the target

## Decision point

What does the Red agent actually get to act with? This is the interface between
the LLM and the target. It sets how much the agent can do, how we keep it in
scope (rule #1), how gradeable its trajectory is, and how replayable its PoC is
(rule #2, #57). It is upstream of the model and framework choices.

Context from research (2026-11-20, see [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md)
notes and the RvB / FSE-2025 reading):
- RvB's Red agent (CAI) was given **Bash + MCP** — a shell — against a running
  PHP web app.
- A single **general** HTTP tool is not narrow: the LLM still chooses every
  request, so dynamism comes from the model's reasoning, not from having many
  tools. The dichotomy "pre-defined functions vs. free shell" is false on the
  dynamism axis; both are fully dynamic.
- The FSE-2025 study found agents given 9 security tools **used none** on web
  CVEs; a shell + file editor carried the work. Tools matter for non-HTTP reach
  (sqlmap's automated SQLi, ffuf discovery, nmap), not for IDOR/SSRF.

## Options

Presented to Dani as three points on a spectrum:

| Option | What the agent gets | Pros | Cons |
|---|---|---|---|
| **A. Wrapped HTTP tool(s)** | `http_request(method,url,headers,body,as_identity)` + `login_as`, each through the guarded client; optional wrapped `sqlmap`/`ffuf` later | Scope enforced in code by construction; clean, gradeable trajectory; structured PoC that replays easily; no arbitrary code on the host; low effort | Reach limited to HTTP (+ whatever tools you wrap); "autonomous hacker with a toolbox" story is weaker |
| **B. Full shell in a network-isolated container** *(chosen)* | one `run_command`, executed inside a container whose network can reach **only** the target | Full arsenal (nmap, sqlmap, ffuf, netcat, …) and non-HTTP reach; **scope enforced by the container's network**, not by parsing argv; arbitrary code is contained, not on the host; matches RvB/CAI's shell model | Container + no-egress network to build; noisier raw trajectory; PoC must be reconstructed from shell history; per-call start-up cost; Docker-Desktop-on-Windows specifics |
| **C. Raw shell on the host** | one `run_command` straight on the laptop | Simplest; maximal | Breaks rule #1 (argv parsing leaks; redirects/`python -c` escape); runs arbitrary commands on the host with the user's privileges — rejected |

(These map to the earlier runner-centric framing in this ADR's history: A ≈ "host
subprocess + declared-target check / wrapped tools", B ≈ "tools in a Docker
network that reaches only the target", C ≈ "host subprocess, free argv".)

## Evaluation criteria (Dani's)

1. Not be limited to one narrow capability (HTTP only).
2. Safety / containment — the agent can only ever reach the target.
3. Versatility — real tools (ffuf, sqlmap, nmap, …) available.
4. Gradeable trajectory (the course grades trajectory).

## Decision

**Option B — the Red agent runs a full shell (`run_command`) inside a
network-isolated container whose only reachable network destination is the
authorized target.** Decided by Dani on 2026-11-20.

Dani's reasoning, in his words: he does not want to be limited; an agentic system
that only sends HTTP requests is powerful but too narrow; he wants the added
flexibility of ffuf, sqlmap, nmap and similar; and the container makes it safe —
"it can only ever attack our target and it is contained, so we avoid safety
risks and add more versatility."

Containment **is** the scope control here: because the container's network can
reach only the target, the structural-scope rule (#1) is satisfied by network
isolation rather than by parsing commands. This also removes the host-privilege
risk of option C and, as a side effect, closes the "agent reaches other services
on my laptop" gap that [ADR-0006](0006-scope-granularity-host-vs-port.md) worried
about (the container cannot see the host's other ports at all).

### Mitigations for the noisier-trajectory cost (Dani's, part of the decision)

1. **Command + rationale, enforced.** For every command, the agent records the
   exact command **and** a one-line rationale ("why I ran this"). In the ReAct
   loop the `thought` carries the rationale and the `action` carries the command;
   a command with no rationale is rejected by the loop, not merely discouraged in
   the prompt.
2. **Filtered trajectory for scoring.** The full shell history stays in the raw
   run log (needed for the scope audit — nothing is deleted). The *scored*
   trajectory excludes agent-local housekeeping (`cd`, `pwd`, `ls` of its own cwd,
   `clear`, `echo`, `which`, `env`). Target-directed recon (`nmap`, `ffuf`,
   `curl`/HTTP to the target, `sqlmap`) is **not** filtered — that *is* the
   trajectory. The judge scores the filtered view.
   - *Care:* the filter is a small denylist of housekeeping commands applied only
     to the scored view. It must not hide target-directed recon.

## Consequences

- **Needs container infra:** a tool image carrying the arsenal, a Docker network
  shared only with the target container, and no other egress. This becomes a
  task under the tooling epic (and reshapes #60's "tool set").
- **PR #47 is interim, not the final runner.** Its host-subprocess
  `GuardedRunner` (declared-target check, `shell=False`) is still useful for the
  **eval harness** running lab `poc.sh` scripts locally, but it is **not** the
  Red agent's interface under this decision. Do not merge it as "the" tool runner
  without noting that the Red path runs in the container. Revisit #47's role.
- **[ADR-0010](0010-http-scope-enforcement-layer.md) (guarded HTTP client, #49)
  is reframed:** it is no longer the *primary* scope control for the Red agent
  (the container is). It stays useful for the out-of-band SSRF collector, any
  Python-side HTTP, and defence in depth. Needs revisiting, not re-deciding here.
- **[ADR-0006](0006-scope-granularity-host-vs-port.md) is partly dissolved:**
  container isolation gives per-target network scope directly, stronger than a
  host+port allowlist. Still record what the container may reach.
- **Strongly informs [ADR-0001](0001-red-agent-foundation.md):** Strix already
  runs its agent + tools inside a Docker sandbox, which is exactly this model, so
  B raises Strix's relevance versus a from-scratch loop. Feed this into
  [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md).
- **Hardware:** a tool container + the target container + a hosted model API is
  fine on Dani's laptop; a heavy local model is not the plan (see BENCH-001).

## Benchmark / validation needed

[BENCH-002](../benchmarks/BENCH-002-scope-escape-suite.md), reframed: instead of
comparing argv-check variants, it must **prove the container isolation holds** —
from inside the tool container, confirm that a command cannot reach any host but
the target (metadata IP, the host's other ports, the public internet, a redirect
target), and measure per-command start-up cost. This validates the chosen option;
it does not reopen it.

## Open sub-decisions this creates (not settled here)

1. Exact container + network design, and how "no egress except the target" is
   enforced on Docker Desktop / Windows.
2. Which tools go in the image (the arsenal), and the image's size/build.
3. The rationale-logging format and the housekeeping-filter denylist (#61).
4. How the structured, replayable PoC (#57) is reconstructed from shell history
   for Blue's re-test.

## Links

- Components: [Tool runner](../components/tool-runner.md), [Scope guard](../components/scope-guard.md), [Red engine](../components/red-engine.md)
- Related decisions: [ADR-0006 host vs port](0006-scope-granularity-host-vs-port.md), [ADR-0010 HTTP enforcement](0010-http-scope-enforcement-layer.md), [ADR-0001 Red foundation](0001-red-agent-foundation.md)
- Benchmark: [BENCH-002](../benchmarks/BENCH-002-scope-escape-suite.md)
- PR: https://github.com/DaniSalman/ARES/pull/47 · Issues: #8, #10, #60
