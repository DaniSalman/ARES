# Design

## Context

- See proposal.md. The reference is `BaaRai/ARTEX@e38f58d`, selected by the user.
- Reference behavior the engine follows:
  - **Planner tools** (`agent/tools.go:2864`): `graph_overview`, `node_detail`,
    `expand_digest`, worker trace lookup, `add_intent` (with `parent_ids` that must be
    fact/finding ids, and a priority), and `goal_met`.
  - **Worker tools** (`agent/tools_insert.go:714`): intent context, `list_findings`,
    `add_finding`, `record_fact` (linked to the running intent, evidence checked against the
    intent's recorded activity), and the execution tools.
  - **Terminal causes:** error → blocked; MaxTurns → exhausted; the planner kill or end →
    stopped.
- ARES constraints that override the reference where they conflict:
  - the structural allowlist (rule 1);
  - the confirmer owns `confirmed` (rule 2);
  - grounding: intents need verified parents.

## Goals / Non-Goals

**Goals:**
- A runnable, testable v2 engine that follows the reference's division of labor and its memory
  rules.

**Non-Goals:**
- Concurrency, session compaction (T11/T13), run-time scope widening (Q13), and BaaRai extras
  (Q12).

## Decisions

### D1. Single-process, synchronous scheduling

- **Chosen:** the planner round, then one worker intent, then the next planner round. A planner
  round is triggered after each settled intent, which is the sequential equivalent of the
  reference's event-driven rounds.
- **Alternative: a worker pool with threads.**
  - Con: SQLite is single-writer, and the roadmap defers the pool (T13).
- **Alternative: run every open intent before the next round.**
  - Con: it delays the planner's reaction to new evidence.

### D2. A fresh model session per planner round and per worker intent

- **Chosen:** start each planner round and each worker intent with a fresh session.
  - Durable state is the graph, read through the overview and the lookup tools, plus the action
    records.
  - The reference instead keeps long-lived sessions with Norma compaction, which is not read yet
    (T1.2b/T11).
  - This is recorded as an interim deviation.
- **Alternative: long-lived sessions without compaction.**
  - Con: context grows without bound and breaks long runs.

### D3. Reuse the v1 action bodies through one adapter (`planner/actions.py`)

- **Chosen:** the adapter wraps the committed v1 pieces: `http_exchange`, `_run_command_body`
  and `_emit_finding_body`, with the real confirmer.
  - This leaves one scope-checked implementation, and the benchmark arms keep identical tools.
  - ADR-0020's unfinished preflight is not imported, because it currently fails four v1 tests.
    Swapping it in later is a one-file change.
- **Alternative: copy the bodies into v2.**
  - Con: two security-critical copies that drift apart.

### D4. Schema changes are additive, with an in-place migration

- **Chosen:**
  - `ALTER TABLE ... ADD COLUMN` only if the column is missing, checked with `PRAGMA table_info`;
  - new tables with `CREATE TABLE IF NOT EXISTS`;
  - `summary` and `covers` added to the enums.
  - `validate_edge` makes `covers` go summary → intent or fact.
  - `derived_from` parents stay restricted to fact or finding, so a summary can never ground an
    intent (MT-6).
- **Alternative: a separate v2 database.**
  - Con: it splits lineage and breaks the existing viewer and coverage queries.

### D5. Content version

- **Chosen:** bump `content_version` on every state change and on summary rewrites, as in the
  reference. Signatures then go stale exactly when content changes.

### D6. The observed-evidence check

- **Chosen:** normalise whitespace, then require the evidence to be a substring of one of the
  intent's recorded raw outputs, kept in memory for the intent. Otherwise refuse with guidance.
  - This mirrors the reference's "evidence is checked against this intent's recorded activity".
- **Alternative: accept and downgrade to `inferred`.**
  - Con: silently changes what the model asserted.

### D7. Summarizer

- **Chosen:** use the same LiteLLM seam with no tools. The member evidence goes in a block
  marked as untrusted data, and the body is redacted.
  - Maintenance runs synchronously at the start of each round.
  - The reference's 60 s cooldown and 5-minute cap exist to throttle a background goroutine.
    With synchronous rounds there is nothing to throttle, so they are not applied. This is
    recorded as a deviation.

### D8. Stall rule

- **Chosen:** stop after 2 consecutive rounds with no open intent.
  - This is an ARES bound (labeled [ARES-adaptation]) until T9.2 verifies the reference's stall
    floor.

## Risks / Trade-offs

- **[Fresh sessions lose conversational nuance]** → The overview, lookups and action records
  carry durable state. T11 adds compaction.
- **[A scripted end-to-end test only proves the wiring]** → A live-model run is a separately
  authorized benchmark (M16).
- **[The ADR-0020 merge later]** → The adapter isolates it.

## Migration Plan

Additive. Old DBs migrate on open. Rollback means not selecting `--engine planner`. The added
columns are ignored by v1.
