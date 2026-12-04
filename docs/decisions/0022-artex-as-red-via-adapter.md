# ADR 0022 — ARTEX is the Red system, connected through an adapter

- **Status:** ACCEPTED
- **Decided by:** Dani Salman (project owner), 2026-12-04, in the integration session.
- **Date:** 2026-12-04
- **Area:** red / orchestrator (cross-area)
- **Relates to:** [0001](0001-red-agent-foundation.md) (Red foundation),
  `0014-red-loop-substrate-sdk` and `0016-artex-asset-graph-in-loop` (on feature
  branches — reconcile numbering/links at merge), and the
  `add-adversarial-repair-loop` OpenSpec change.
- **Amends, for the adversarial repair loop:** 0001/0014 — the loop's Red role is
  ARTEX, not ARES's SDK ReAct engine.

## Context

The adversarial repair loop needs a Red system that produces the detailed
reports, PoCs, evidence, graph/memory and steerable chat the whole design depends
on (handoff A04/A07, §8). ARES already has its own SDK ReAct Red engine (ADR-0001
as amended by 0014). The design question is what drives Red **inside the loop**.

The owner has tested the normal upstream ARTEX product and wants it preserved
whole — its native planner, workers, graph, memory, reports and chat — rather
than reimplemented or replaced.

## Decision point

How does the adversarial repair loop obtain Red investigation?

| Option | What | Pros | Cons |
|---|---|---|---|
| **A. ARTEX as the Red system, via an adapter** *(DECIDED)* | Run the real, pinned ARTEX product as its own service; ARES connects through `src/ares/game/artex_adapter.py` over ARTEX's HTTP API (tasks, activity, findings, report, traffic, task-main-agent chat, native retests). ARTEX's planner/workers/graph/memory stay intact. | Reuses ARTEX's investigation depth the loop is built around; preserves the tested product; keeps the AGPL/MIT boundary clean (separate process, no vendored source); ARES adds only translation + import, never a second Red brain | ARTEX ≠ the ADR-0001 engine; a running ARTEX service must be provisioned and its config recorded; cross-process reconciliation to get right |
| B. Drive ARES's SDK ReAct engine as Red in the loop | Reuse the 0001/0014 engine | No new foundation; one codebase | Discards ARTEX's reports/PoCs/retests/graph the design assumes; much weaker Red |
| C. Build an ARTEX-inspired reimplementation inside ARES | Port ARTEX's ideas into ARES code | One language/stack | Rebuilds a mature product; drifts from the tested behavior; large effort; no benefit over A |

**Decision: Option A.** Do **not** substitute ARES's SDK Red engine for ARTEX in
the loop, and do **not** build an ARTEX-inspired replacement. Connect the real
ARTEX through an adapter.

## Pinned reference and runtime configuration

- **Repository + revision:** `BaaRai/ARTEX` @
  `e38f58d46ef25c8a1929e9ff4809b9fad793e139` (after tag `v0.7.1`, 2026-12-02) —
  the binding reference in
  [`../research/artex-reference-selection.md`](../research/artex-reference-selection.md)
  and the pin used for BENCH-006. **License: AGPL-3.0** (ARES is MIT).
- **Integration boundary (license + safety):** ARTEX runs as a **separate
  service**; ARES calls it only over the pinned HTTP API through the adapter and
  the scope guard. ARTEX source is **not vendored** into the ARES tree. Every
  ARTEX call is still fronted by `src/ares/scope` before any socket opens.
- **Runtime configuration to record and verify before any loop run** (source
  defaults do NOT establish the running instance — handoff §8.1): the effective
  planner/worker prompts and tool bindings — **including which worker-prompt
  variant is active** (stock prompt id 6 vs the Tier-1 page-source-inspection
  prompt id 9; see "ARTEX variants" below); `traffic_capture` and
  `agent_traffic_binding` (these were OFF in BENCH-006, so those findings were
  native-unverified — the loop's dedicated authorized instance must enable them
  for bound proof); LLM mode on (not rule-mode); and the per-task target, goals,
  credentials, timeout and structural scope, preconfigured at task creation. The
  adapter records the observed effective config of the instance it talks to; it
  does not change another operator's running instance.

## ARTEX variants (which prompt build the instance runs)

The adapter talks to one running ARTEX instance; which *build* that instance
runs is a recorded runtime fact, not a code difference in ARES. Two variants are
in play, differing **only** in the editable worker system prompt (DB table
`agent_prompts`, `agents.current_prompt_id` for agent_id 4 = `worker`); the
pinned revision `e38f58d4`, the binaries, the gate code and the API are identical
across both. The adapter must **record which variant it is talking to** as part
of the effective runtime config (worker-prompt version + whether the body carries
the "Page-source inspection" paragraph).

| Variant | Worker prompt | Role | Evidence |
|---|---|---|---|
| **Stock** *(tested baseline)* | built-in `workerDefaultTmpl` (DB prompt id 6, version 1) | The as-downloaded, BENCH-006-validated build; the reference every delta is measured against. **Do not retro-edit its results.** | BENCH-006 (crAPI): 19 findings. etta task 5: missed the page-source secret, 1 finding. |
| **Tier-1 page-source-inspection** *(explicit fork variant)* | built-in body **+** a generic prompt-only "Page-source inspection" paragraph (DB prompt id 9, version 2); fork branch `ares/page-source-inspection` @ `d9ae251` on the Kali `~/ARTEX` host | A measured prompt-only delta that nudges the worker to scan already-fetched bodies for embedded/encoded secrets. **No code/enforcement change** (the enforced Tier-2 gate criterion is explicitly **held**). | etta task 7 ("Tier1 retest v2"): blind re-run in progress. |

- **Reversibility / switching:** the variant is a DB pointer, not a rebuild —
  `UPDATE agents SET current_prompt_id=6 WHERE id=4` restores stock; `=9` selects
  Tier-1. The server reads the prompt live per worker dispatch
  (`server/server.go:262`), so the switch takes effect on the next dispatch with
  no restart.
- **Operational default is NOT yet decided.** Per the owner, stock stays the
  tested baseline and Tier-1 is preserved as an explicit alternative; the default
  the loop runs under will be **selected after comparing the two** (the blind
  stock-vs-Tier-1 etta delta, plus a regression check that Tier-1 does not hurt
  targets stock already handles well, e.g. crAPI). Until then the adapter treats
  the variant as a recorded run parameter and neither variant is hard-wired.
- Full operational detail (go-live recipe, rollback, blind-validation protocol,
  the "never hint etta's answer" rule) lives in
  [`../HANDOFF-artex-page-source-inspection.md`](../HANDOFF-artex-page-source-inspection.md).

## Consequences

- `src/ares/game/artex_adapter.py` (handoff R03) speaks the pinned ARTEX API;
  ARES never embeds ARTEX's loop. `cai-framework` remains forbidden (ADR-0001);
  this ADR adds no dependency to the ARES install.
- The SDK ReAct engine (0001/0014) is unaffected as a standalone single-loop Red
  for v1 component work; the **loop** uses ARTEX.
- A benchmark is not required to make this product choice; loop efficacy is still
  measured by the matched P1/P2/L evaluation (handoff §19.2), and native ARTEX
  "verified" labels never substitute for ARES independent confirmation.
- `docs/ARCHITECTURE.md` updated to reflect ARTEX-as-Red-via-adapter.

## Note on the vault

`docs/DECISIONS.md` and ADRs 0004–0021 live on unmerged branches; `main` carries
only 0001–0003. The number 0022 is chosen beyond every number currently in use
across branches; final numbering and the `DECISIONS.md` row are reconciled when
this integration merges (handoff §17.1).
