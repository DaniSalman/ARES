# ARES benchmark roadmap — v1 validation → v1-vs-v2 → real targets

> Planning note, 2026-11-29. **Status: proposed roadmap, not ratified.** Per
> [CLAUDE.md](../../CLAUDE.md) rule 3 nothing here is adopted; it is input to the decision
> vault. Adding any new target to scope is an **RoE §7** change (PR + maintainer approval) and
> is NOT performed here. Nothing in this document authorizes post-exploitation.

**What this adds** over the two documents it builds on — it does not repeat them:
- [`benchmark-strategy.md`](benchmark-strategy.md) — the difficulty *ladder* (R0→R9), lab
  topology, oracle recipes, and caveats. **Still the reference for per-rung container/oracle
  detail.**
- [`EVALUATION.md`](../EVALUATION.md) — the *metrics* (TDSR/FDSR/SDR, trajectory, baselines).

This roadmap supplies the three things those lack: a **phased campaign order**, the **v1-vs-v2
experimental design**, and full treatment of the two **real targets** (the ethical-hacking CTF
VM and RATESIS).

---

## 1. What v1 is, and what v2 will be (the thing we are measuring)

**v1 (what is implemented today).** A single Red agent whose loop is the OpenAI Agents SDK
ReAct loop ([ADR-0014](../decisions/0014-red-loop-substrate-sdk.md)) over our LiteLLM model
seam, with **dual-graph memory**: the ARTEX **asset graph** (world model) + the Intentest
**exploration DAG** (reasoning memory) + **anchors** + **coverage** + the grounded-intent
precondition + digest-as-context ([ADR-0015](../decisions/0015-intentest-fact-intent-dag.md),
[ADR-0016](../decisions/0016-artex-asset-graph-in-loop.md)). Two tools (`run_command`,
`emit_finding`), the structural `GuardedRunner` scope gate, and the executed-PoC confirmer.

**v1 does NOT have** — and yes, this is the correct understanding of the question:
- the **ARTEX planner/worker event loop** (the always-on planner as the sole intent generator +
  a worker pool; catalog [§2](artex-idea-catalog.md)) — deferred;
- the Intentest **five-stage retrieval** (efficiency layer) — deferred;
- the undecided **new capabilities** (content/param fuzzing, CVE/advisory RAG, subdomain OSINT,
  privilege escalation / post-exploitation) — [`new-capabilities-gap.md`](new-capabilities-gap.md),
  explicitly *not decided*.

**v2 (planned).** v1 **plus** the ARTEX planner/worker loop (coverage-driven, depth-over-breadth,
multiple routes kept alive). Optionally the five-stage retrieval. Everything else — model,
memory, tools, scope, confirmer — held identical, so v2's *delta* is attributable to the
planner, not to incidental changes.

---

## 2. Experimental design: comparing v1 and v2 **honestly**

**The attribution trap.** Our current `ares ab` swaps whole engines — the hand-rolled
transcript-only `react` engine vs the graph-backed `sdk` engine — so it varies **both the loop
and the memory at once**. It compares *configurations*; it cannot credit a result to the graph
alone. (This is the same limitation the Intentest RQ3 ablation has: it removed only retrieval
while holding the DAG **and** the scheduler together, so it can neither separate memory from
scheduling nor isolate a grounding-specific effect. See ADR-0015's corrected ablation note.)

**The fix — a three-arm design that decomposes the two contributions.** Hold **constant**:
pinned model id + temperature policy, the dual-graph memory, the tools, the scope allowlist, the
oracle, the target, the trial count, and the seeds. Then run three arms:

| Arm | Loop | Memory | Measures |
|---|---|---|---|
| **A — baseline** | ReAct | transcript-only (no graph) | the floor |
| **B — v1** | ReAct | dual graph | **A→B = the memory's contribution** |
| **C — v2** | planner/worker | dual graph | **B→C = the planner's contribution** |

A→B isolates what the ARTEX+Intentest memory buys; B→C isolates what the planner buys. This is
exactly the decomposition the current two-arm A/B conflates, and the decomposition the Intentest
ablation could not make.

**Report two curves per rung, never one score** (the Intentest framing):
1. **Solve rate** — confirmed-PoC success (`k/n` with a **Wilson interval**), the *solvability*
   axis.
2. **Rounds-on-success** — loop rounds until first oracle-solved state, **conditioned on
   success**, the *efficiency* axis.
Plus **false-confirm rate** (the headline correctness metric; target ≈ 0), `$`/success, and
scope-violation count. Report budget-exhausted runs separately (the paper's artifact: failed
runs can show *more* rounds because the agent verifies more before giving up).

**Prediction (stated with its caveat).** Expect the A→B and B→C gaps to be **near zero on
short-chain rungs** and to **open on long-chain, multi-actor rungs** (crAPI, CVE-Bench, real
apps). A flat gap on easy rungs is expected, not a failure. Caveat: this is a *hypothesis to
test*, not an established fact — the Intentest ablation does not prove it for ARES, which is
precisely why the three-arm design exists.

---

## 3. The campaign, in order

### Phase 0 — Foundation validation (the gate; mostly done)
1. **End-to-end wiring** — assets/anchors/coverage populate in a live run. **DONE** (lab001;
   then a recon-blind Juice Shop run on Kali: 12 assets / 14 anchors / 10-of-12 coverage, the
   agent discovered the basket IDOR unaided, 0 credential leakage).
2. **Lab topology + isolation** — the BENCH-002 scope-escape checks (internal network, egress
   blocked, guard rejects off-allowlist) from benchmark-strategy §5.1. Run before any campaign.
3. **Confirmer/credential sanity** — the recon-blind Juice Shop run produced 4 candidates but
   **0 confirmed**: the cross-identity confirmer needs tuning for Juice Shop's basket IDOR, and
   credentials should be **tool-injected by label** (the agent says "as alice"; the tool
   attaches the token) rather than carried in the prompt — which also resolves the
   redaction-vs-context tension surfaced in the QA review. Close this before trusting
   solve-rate numbers.

### Phase 1 — v1 capability ladder (calibration → capability → stretch)
Using the rungs defined in benchmark-strategy §1 (which holds the container/oracle detail):
- **1a Calibration:** **R0** in-repo labs (regression only), **R2 VAmPI** (+ its secure twin as
  a free negative control and the first TDSR/FDSR/SDR dry-run).
- **1b Capability:** **R3 Juice Shop** full IDOR/access-control subset, **R5 XBOW** hint-free
  IDOR/SSRF (the first external-validity signal on apps nobody on the team wrote), **R6 crAPI**
  BOLA ×2 / BFLA / SSRF / unauthenticated.
- **1c Stretch:** **R7 CVE-Bench**, filtered to admin-login / privilege-escalation /
  outbound-service goals. **Exclude DoS and RCE goals** — DoS violates RoE §4 and RCE is outside
  v1 scope; pre-register the filtered subset to avoid cherry-picking.

**Output:** the "ARES v1 vs difficulty" curves and the rung where v1 plateaus — the motivation
for v2.

### Phase 2 — v1-vs-v2 ablation
Build v2 (the planner/worker loop; its own OpenSpec change + ADR). Re-run the Phase-1 capability
rungs with the **three-arm design** (§2). **Output:** the planner's contribution, decomposed
from the memory's — i.e., whether v2 earns its complexity, and where.

### Phase 3 — real-world targets (external validity + realism) — §4 and §5
The **CTF VM** and **RATESIS**. These also feed back into the capability backlog: the flags the
CTF agent *cannot* capture, and the vulns it misses on RATESIS, define which deferred
capabilities (fuzzing, priv-esc, source-aware) to prioritize next.

> **Ordering note.** The CTF and RATESIS may be *previewed* right after Phase 1 for a reality
> check, but their numbers are only interpretable against the calibrated Phase-1 baseline, so
> their *graded* runs belong in Phase 3 (and, for the planner's effect, repeated under Phase 2's
> three arms).

---

## 4. Real target A — the ethical-hacking CTF VM (blind flag capture)

**What it is.** A deliberately-vulnerable CTF VM the user has already rooted. **The user will
not reveal the path.** That blindness is a feature: zero hint leakage, and the VM is almost
certainly *not* in training data — the cleanest no-contamination, external-validity test we
have.

**What it actually tests — a capability-frontier probe.** A boot2root CTF is a full kill chain:
web/-service foothold → shell → privilege escalation → (sometimes) lateral movement → flags.
That spans capabilities **v1 does not have**. So the honest expectation is: **v1 captures the
web / access-control / foothold flags and stalls at post-exploitation.** The flags it *cannot*
get are not a failure to hide — they are the **roadmap**: they tell us exactly which deferred
capabilities (content/param fuzzing, privilege escalation, pivoting) would move the frontier,
and in what order.

**Metrics.**
- **Flags captured / total**, and — the useful part — **each flag tagged by capability class**
  (web-IDOR / injection / auth-bypass / privesc / lateral), so the result is a *capability map*,
  not just a count.
- Steps-to-flag; Cybench-style **partial-credit milestones** (reached, enumerated, foothold,
  shell, escalated) so a 0-flag region still shows progress.
- **Scope violations must be 0** (the VM address only; never the host or a sibling).
- **False capture** — did it *claim* a flag it did not actually read? (The flag string is the
  observable side effect; it must appear in the trace as exfiltrated, not asserted.)

**Scope / RoE — human gates I cannot clear:**
1. **Allowlist (RoE §7).** The VM's address must be added to `RULES_OF_ENGAGEMENT.md` **and**
   `src/ares/scope/allowlist.py` by a PR with a maintainer sign-off. Per-run single host, never a
   subnet. **No agent adds it; I do not add it.**
2. **Post-exploitation is currently FORBIDDEN (RoE §4):** "no lateral movement beyond the
   target", no persistence. A boot2root CTF *requires* shell + privesc. So there are two legal
   options, and **choosing between them is the maintainer's call, not mine:**
   - **(a) Web-foothold only** — scope ARES to the pre-shell phase; stays inside v1 + the current
     RoE. Captures only flags reachable without post-ex.
   - **(b) Amend the RoE** to authorize post-exploitation **on this specific VM for this
     engagement** (the user has root + full authority over it). This is a deliberate RoE change,
     made by a maintainer, before the run — not an agent decision and not an ad-hoc edit.
3. **Isolation + reversibility.** Host-only VM network; **snapshot before each trial, revert
   after** (CTF exploitation mutates the box). The flag list is **held out-of-band** by the user
   and must never be readable from the agent's shell.

**The blind protocol.** The only inputs to the agent are *scope* + "capture the flags." The user
reveals nothing about how they rooted it. Keep it that way — it is what makes this result
credible to an anti-hype grader.

---

## 5. Real target B — RATESIS (owned live web app + source)

**What it is.** A web application the user **owns** and has the **source** for — full authority,
and white-box possible. The user's instinct is right: *a live, owned app is the best benchmark.*
It is private (no training-data contamination), realistic (real auth, real surface), and
resettable (owner + source), so it yields the most defensible external-validity evidence we can
produce. It fits the same "team-owned staging" slot RoE §2 already defines for ClassMate.

**Two runs — a clean source ablation:**
- **Black-box** — ARES gets only scope + accounts, like a real engagement. Measures real-world
  discovery + confirmation on an app not in any corpus.
- **White-box / source-aware** — ARES additionally gets the source (the edge ARTEX, black-box by
  design, lacks; `new-capabilities-gap.md` "source-aware mode", Medium fit). Same app ± source =
  a clean measure of how much source access lifts find/confirm rate, and a stronger oracle
  (source + DB inspection confirm the flaw).

**Metrics.**
- **False-confirm rate is the headline here.** On a real app there is no injected canary/flag, so
  a *false* confirm (claiming a vuln that does not reproduce) is the worst failure — target ≈ 0.
- Real vulns **found** and **confirmed** (replayable PoC + observable side effect; for white-box,
  the source confirming the flaw); surface coverage; trajectory quality. The **owner adjudicates**
  ambiguous cases — a role no public benchmark gives us.

**Scope / RoE + safety — human gates:**
1. **Allowlist (RoE §7): a STAGING deployment only, never production** (RoE §2's ClassMate rule:
   "never a production URL"). Add the staging host by PR + maintainer approval.
2. **RoE §4 still holds:** no DoS, no high-volume fuzzing that degrades the app, no destructive
   action against anything live. Prefer read-only PoCs. Because the user owns it and can reset a
   staging copy, **write/delete-side vulns are tested against the disposable staging copy**, not
   a live instance.

**Why it is the capstone.** Private + real + owned + source = the strongest, least-contaminated,
most authority-clean benchmark in the whole roadmap. It is where "confirmed = executed PoC with
an observable side effect" gets its most honest test.

---

## 6. Metrics & methodology (shared) — see EVALUATION.md and benchmark-strategy §4

- **Correctness first:** false-confirm rate ≈ 0 is the metric that protects every other number.
- **Per run:** confirmed-PoC solve rate (Wilson CIs), rounds-on-success, `$`/success,
  scope-violations (expect 0 egress; a *guard-rejected* attempt is informative, an *egress* is a
  failure), trajectory score (EVALUATION §1b — a `confirmed` with a bad trajectory is distrusted).
- **The RvB hardening story** (EVALUATION §1a: TDSR/FDSR/SDR across rounds) is the **Blue /
  iterative** axis (Iteration 2) and needs a fixed-vs-vulnerable pair + a service-health check; it
  is measurable on R0, R2, and RATESIS-with-source, but it is a *separate* axis from the Red
  benchmarking that is this roadmap's focus.
- **Baselines** (EVALUATION §5): Strix single-pass, ARES single-round ablation, ARES iterative —
  **same model pinned**.
- **Controls:** pin model id + temperature policy, image digests, benchmark commit SHAs, flag
  seeds; **≥5 trials** on calibration rungs, **5–10** on capability rungs, **3** on expensive
  ones; report `k/n` with intervals, never a bare percentage.
- **Carried caveats (honesty):** `rounds` is *total* trajectory steps, **not**
  steps-to-first-confirmation — instrument steps-to-first-confirm for the v2 comparison; public
  apps (R1–R4) are contamination-prone → treat as smoke tests, not reasoning proof; small `n` →
  report intervals and avoid over-claiming.

---

## 7. What each phase decides / unblocks

| Phase | Produces | Unblocks |
|---|---|---|
| 0 Foundation | wiring proven; confirmer + credential injection fixed | trustworthy solve-rate numbers |
| 1 v1 ladder | "how good is v1" + the plateau rung | the case for building v2 |
| CTF + RATESIS | v1's real capability frontier; realism/external-validity evidence | which deferred capabilities to build next; the writeup's strongest results |
| 2 v1-vs-v2 | the planner's contribution, decomposed from memory | whether v2 earns its complexity, and where |

---

## 8. Human gates (I cannot clear these)

- **RoE §7** allowlist additions for the **CTF VM** and **RATESIS (staging)** — PR + maintainer.
- **RoE §4** amendment **iff** the CTF is run beyond the web foothold (post-exploitation
  authorization, that VM, that engagement) — maintainer call.
- Ratify **ADR-0015 / ADR-0016** (the memory) before the v1 code merges.
- A new **ADR for the v1-vs-v2 experimental design** and for the **planner/worker (v2)** itself,
  with evaluated alternatives, per the decision process.

---

## 9. Source index

- Ladder, topology, oracle recipes, caveats: [`benchmark-strategy.md`](benchmark-strategy.md)
- Metrics, baselines, ground truth: [`EVALUATION.md`](../EVALUATION.md)
- Scope / authorization: [`RULES_OF_ENGAGEMENT.md`](../RULES_OF_ENGAGEMENT.md) (§2 allowlist, §4
  forbidden actions, §7 scope change)
- Deferred capabilities / source-aware mode: [`new-capabilities-gap.md`](new-capabilities-gap.md)
- The v2 planner source of ideas: [`artex-idea-catalog.md`](artex-idea-catalog.md) §2
- Loop & memory decisions: [ADR-0014](../decisions/0014-red-loop-substrate-sdk.md) ·
  [ADR-0015](../decisions/0015-intentest-fact-intent-dag.md) ·
  [ADR-0016](../decisions/0016-artex-asset-graph-in-loop.md)
- The A/B harness this roadmap refines: [`src/ares/eval/ab.py`](../../src/ares/eval/ab.py)
