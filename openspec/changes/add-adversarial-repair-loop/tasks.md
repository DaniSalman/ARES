# Tasks — adversarial repair loop (review-first, R01–R09)

The living todo for this change. Each row is sized to be closeable by one PR
(AGENTS.md §1, `openspec/config.yaml` task rules). Handoff §17.2 is the source.
Check a box only when its code + tests are green.

## R01 — current spec and shared review states  ← IN PROGRESS
- [x] `src/ares/game/contracts.py`: active-profile enum (§2.4), planner action
      vocabulary (§5.1), and the four separate status axes (§6.3) — native
      verdict / planner review / recorded execution evidence / independent
      verification — with invariants that forbid collapsing them.
- [x] `tests/game/test_contracts.py`: a review decision never yields
      `confirmed`; `confirmed` requires executed evidence; `verified_accepted`
      requires a confirmation + gates; profile gates the verified-only actions.
- [ ] `openspec validate add-adversarial-repair-loop --strict` passes.
- [x] Decisions recorded: DP-1 (loop is the main goal, not deferred) and DP-2
      (ARTEX as Red via adapter) resolved by the owner in `design.md`;
      ADR 0022 written; `docs/ARCHITECTURE.md` §3/§7/§8 updated.

## R02 — campaign/controller foundation  ← DONE (local)
- [x] `journal.py` (one state writer, intent-before-action, immutable result
      refs, restart reconciliation), `budget.py` (reservations/settlement),
      `gitlayer.py` (accepted vs provisional source — port Samer's @ `cd3e8f3`),
      `deployments.py` (deployment identity bound to source commit + tree hash).
      Depends on R01. 37 tests (`tests/game/`), ruff + mypy clean.

## R03 — ARTEX adapter and report importer  ← DONE (local)
- [x] `artex_adapter.py`: connect the real pinned upstream ARTEX
      (`BaaRai/ARTEX @ e38f58d4…`, ADR 0022), preserving its native planner/
      workers/graph/memory/reports/chat — talk to it as a separate service over
      its HTTP API, never embedding or vendoring it. Launch/poll/close
      version-bound tasks; preserve reports/PoCs/available evidence + native
      status with cursors & hashes; record the instance's effective runtime
      config (prompts, tools, `traffic_capture`/`agent_traffic_binding`, scope,
      and **which worker-prompt variant is active** — stock vs Tier-1
      page-source-inspection, ADR 0022; the default is selected later after the
      blind comparison, so the adapter records the variant, never hard-wires it).
      No universal verifier. Depends on R02. Built over an `ArtexTransport`
      Protocol seam (ARTEX stays a separate service) + `evidence.py` immutable
      content-addressed store; native labels imported as axis-1 `NativeClaim`
      only; scope-fenced + journaled. 20 tests. ruff + mypy clean.

## R04 — real planner report review
- [ ] `planner.py`: planner reads original material, emits `accept_for_blue` /
      `ask_artex` / `hold` / `decline_for_repair` with evidence refs,
      assumptions, concrete questions. No category-only substitute. Depends R01–R03.

## R05 — targeted ARTEX clarification
- [ ] Task-main-agent follow-up through the controller; observe the answer and
      any resulting work; correct lifecycle/deployment/budget; bound repetition.
      Depends R03–R04.

## R06 — real Blue handoff and review
- [ ] `blue_adapter.py`: lossless adapter over `BlueSystem.remediate` with
      current-parent workspace; full qualified brief; review the actual diff/
      result; clarification/revision seam with explicit candidate identity.
      Depends R02, R04.

## R07 — candidate challenge and working continuation
- [ ] Safe build/deploy; ARTEX challenge grounded in Blue report/diff; planner
      reviews result → retry/hold/continuation; rollback to exact parent; record
      `review_selected` (never verified repair). Depends R03, R05–R06.

## R08 — cumulative rounds, console and publication
- [ ] Next Blue attempt uses the current selected source; journal-driven UI
      events; complete costs/uncertainty + review package; preserve Ibrahim
      publisher protections + explicit publication. Depends R07.

## R09 — first-version demonstration and failure tests
- [ ] Real report → review → Blue → diff review → ARTEX challenge →
      review-driven decision; failure-mode tests (handoff §18: contradictions,
      bogus claims, stale IDs, budget/recovery, false verified labels). Depends R04–R08.

---
Deferred (NOT this change): the T-series executed-verification extension
(independent confirmation, full gate matrix, attribution, sealed eval,
`verified_accepted`). See handoff §17.3.
