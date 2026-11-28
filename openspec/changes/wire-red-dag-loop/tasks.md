# Tasks

> Scope: this change only (see [proposal.md](proposal.md) / [design.md](design.md)). Gated by
> [ADR-0015](../../../docs/decisions/0015-intentest-fact-intent-dag.md) (`proposed`); the PR
> stays **draft** until the ADR is `accepted`, a teammate reviews, and the end-to-end
> benchmark has run. Clean-room: no ARTEX/Intentest source is copied; ARES stays MIT. Unit
> tests inject fake data (temp SQLite, fake model, fake confirmer — no network, no key) in the
> project's existing deterministic style. Scope enforcement (`GuardedRunner`/`ScopeGuard`) is
> NOT modified. Groups are ordered; each is ≤ ~half a day and independently verifiable.

## 1. Back edge (G1) — graph core

- [x] 1.1 In `src/ares/red/graph/types.py` add `EdgeRelation.PRODUCES = "produces"`. Verify
  `tests/test_graph_types.py` asserts the new member and that the member set is exact.
- [x] 1.2 In `src/ares/red/graph/lineage.py` extend `validate_edge`: a `produces` edge is legal
  only when `parent_kind is INTENT` and `child_kind is FACT`; reject otherwise. Verify
  `tests/test_graph_lineage.py` asserts `intent produces fact` is accepted and
  `fact produces fact` / `intent produces intent` are rejected.
- [x] 1.3 In `src/ares/red/graph/store.py` add `record_fact(..., produced_by: int | None = None)`
  so a fact can be recorded and linked to the producing intent by a `produces` edge in one
  transaction (append-only: always a new fact row), reusing `neighbors(...)` to read it back.
  Verify `tests/test_graph_store_exploration.py` asserts the fact is reachable from the intent
  along `produces`, and a `produces` edge whose parent is a fact is rejected.

## 2. Grounded-intent precondition (G2) — graph core

- [x] 2.1 In `src/ares/red/graph/store.py` add a pure `Store.is_grounded(intent_id) -> bool`:
  true iff the intent has ≥1 incoming `derived_from` edge from a `fact` with
  `confidence == observed` or `state == origin`, or from a `confirmed` finding. Covered by
  `tests/test_graph_precondition.py` (grounded / ungrounded / inferred-only / origin / finding).
- [x] 2.2 Hook the gate into `Store.set_state`: moving an `intent` to `running` when
  `not is_grounded(...)` raises `UngroundedIntent` (subclass of `IllegalTransition`) and leaves
  the node unchanged; all other transitions are unaffected. Verify `tests/test_graph_precondition.py`
  asserts: a grounded intent authorizes; an ungrounded one is rejected and stays `open`; an
  inferred-only one is rejected; only the `running` transition is gated.

## 3. Graph digest (G3b) — read builder

- [x] 3.1 Add `graph_digest(task_id) -> str` (in `store.py` or `digest.py`): goal + verified
  facts + open/pending intents (with justifying facts) + active hints, StripMeta (no internal
  scores), size-capped. Verify `tests/test_graph_digest.py` asserts the digest names the goal
  and an observed fact, omits a dismissed fact, and respects the cap.

## 4. Engine integration (G3a + hybrid context)

- [x] 4.1 In `src/ares/red/sdk_engine.py` open a per-run `Store` (temp path by default,
  configurable), seed an `origin` fact from the briefing + a `goal` node from the objective.
  Verify a test asserts a run creates the store with the seeded origin/goal.
- [x] 4.2 Make the tool bodies write to the graph: `run_command` observations → `record_fact`
  (observed, command as evidence); a proposed probe → a grounded `intent` authorized before
  execution; `emit_finding` → `record_finding` (confirmer unchanged). Verify tests (fake model
  scripted to one IDOR flow) assert the graph holds the facts, the intent, and the confirmed
  finding after a run.
- [x] 4.3 Replace the per-round context assembly so the model input = `graph_digest(task_id)`
  + a bounded recent-transcript tail (hybrid), not the whole `messages` list. Verify a test
  asserts the assembled input contains the goal + a verified fact and is bounded. Leave
  `CustomReActEngine` transcript-only (the no-graph A/B baseline).

## 5. Configurable in-scope target (end-to-end enabler)

- [x] 5.1 In `src/ares/red/targets.py` add a configurable target descriptor (host/base-url +
  identities + health check) beside `start_lab001`, e.g. a Juice-Shop descriptor reachable by
  config, with the health check and teardown. Verify a test (monkeypatched, no real server)
  asserts the descriptor builds a `Target` whose host is passed to the scope guard.
- [x] 5.2 In `src/ares/cli.py` let `run-red --target <name>` resolve a configured target (keep
  `lab001` working). The target host must be on the allowlist or the first command is refused
  (unchanged). Verify `tests/test_cli.py` asserts an unknown target errors and a configured one
  resolves; a scope test asserts an out-of-allowlist host is refused.

## 6. Kali lab harness (supporting files — exercise the flow)

- [x] 6.1 Add `lab/` supporting files (not runtime `src/` code): a pinned `docker-compose`
  sketch (isolated `internal: true` network + attacker container + a target such as Juice
  Shop + a canary listener) and a `README`/run script, from
  [benchmark-strategy](../../../docs/research/benchmark-strategy.md) §3/§5. Document the
  **RoE §7** step to add the per-run target to the allowlist (PR + maintainer approval) — do
  NOT edit the allowlist here. Verify: the compose file is lint-valid and the README's smoke
  sequence (reachability, isolation, guard-refusal, oracle read) is written out.

## 7. DAG on/off A/B (ADR-0015 benchmark enabler)

- [x] 7.1 `src/ares/eval/ab.py`: `run_ab(make_engine, target, objective, *, engines, trials)` runs
  each engine arm N times and tallies per-arm confirmed-PoC success rate and rounds-to-success;
  a trial is a success only on a `confirmed` finding (rule #2). Engine-agnostic (a factory builds
  each engine), so it is unit-testable with fakes. Verify `tests/test_eval_ab.py` asserts the
  tallies and the report shape.
- [x] 7.2 `ares ab` CLI subcommand resolves a target (reusing `run-red`'s resolver), runs the
  `react` (no-graph) and `sdk` (DAG) engines for `--trials` each, writes a JSON report and prints
  a summary. Scope unchanged. Verify `tests/test_eval_ab.py` drives the CLI with a stop-client and
  asserts the per-arm report.

## 8. End-to-end verification (local, deterministic)

- [x] 8.1 A deterministic integration test (`tests/test_dag_loop_integration.py`, fake model +
  fake confirmer + temp store, no network): run the SDK engine against a stubbed target through
  one grounded-intent → observed-fact → confirmed-finding cycle; assert the graph holds the
  lineage, the finding is `confirmed` only via the confirmer, an ungrounded intent was refused
  authorization, and the round context came from the digest. Verify the whole suite stays green
  (`pytest`), `ruff check .` is clean, and `openspec validate wire-red-dag-loop --strict` passes.

## Workflow follow-up

- Keep the PR **draft**; link it to ADR-0015 and to an issue (`Closes #N`).
- Run the end-to-end benchmark on Kali (benchmark-strategy §5 walking path) — the DAG on/off
  A/B — and record the result against ADR-0015 before requesting ratification/merge.
- Obtain one teammate review (AGENTS.md §5); archive the change (`/opsx:archive`) after the
  review requirements are met, and verify the archived result.
