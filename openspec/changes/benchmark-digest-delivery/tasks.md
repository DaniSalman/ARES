# Tasks

Scope is the live digest-delivery comparison described in the proposal and design. Human review of these artifacts precedes implementation. The current `juice` instance and its progress must be preserved.

## 1. Experiment contract

- [ ] 1.1 Record the reviewed experiment choices and alternatives in `docs/decisions/0019-digest-delivery-benchmark.md` with status proposed, link it in `docs/DECISIONS.md`, and create the linked evaluation task under the evaluation story. Verify the task includes the exact arm definitions and trial budgets.
- [ ] 1.2 Add the explicit loopback port-3001 Juice Shop benchmark mapping to `docs/RULES_OF_ENGAGEMENT.md` for maintainer approval. Verify the existing host allowlist and guard are unchanged and the new mapping names disposable benchmark instances.

## 2. SDK context treatment

- [ ] 2.1 Add a default-enabled digest switch through `SdkReActEngine` and `LiteLlmSdkModel` in `src/ares/red/sdk_engine.py`. Preserve graph writes in both arms. Verify a targeted context test shows identical instructions, pinned benchmark briefing, and recent-message suffix, with only the digest changing.
- [ ] 2.2 Document the switch in the SDK interface and verify existing SDK callers and graph tests still pass with default arguments.

## 3. Live target and scoring harness

- [ ] 3.1 Implement a disposable-target lifecycle in `src/ares/eval/digest.py`, pinned to the installed target image ID, mapped only to `127.0.0.1:3001`, and scoped to campaign-owned container names. Verify fake Docker-command tests cover readiness, equivalent setup, port conflicts, and cleanup without touching the pre-existing `juice` container.
- [ ] 3.2 Add independent pre/post View Basket scoring and per-trial results in `src/ares/eval/digest.py`. Verify fixtures cover solved transition, initial contamination, oracle unavailable, intrinsic disagreement, provider error, and budget exhaustion.
- [ ] 3.3 Add paired on/off execution with alternating order, five trials per arm, at most 40 turns per trial, a 15-minute trial deadline, finite model-call timeout, and no automatic trial retries. Verify a scripted engine exercises order, fresh graph state, stopping, and separate infrastructure errors.
- [ ] 3.4 Add a distinct CLI entry point in `src/ares/cli.py` and document its options in `lab/README.md`. Verify parser tests preserve `ares ab` and confirm the new command writes a sanitized report without credentials or response bodies.

## 4. Kali pilot and report

- [ ] 4.1 Sync a committed source archive to a new directory on Kali, verify its checksum and revision, and load the existing remote DeepSeek configuration. Verify the source manifest and model identity without exporting the key or replacing existing ARES directories.
- [ ] 4.2 Run the bounded live pilot on disposable port-3001 targets after the reviewed port mapping is authorized. Verify the original `juice` container ID and start time remain unchanged, and record every trial including failures.
- [ ] 4.3 Write `docs/benchmarks/BENCH-003-digest-delivery.md` and the sanitized structured results. Verify they report sample counts, paired outcomes, uncertainty, latency, steps, available token usage, and any scoring limits without claiming broader or long-horizon capability from one short objective.
- [ ] 4.4 Run Ruff, the relevant tests, the full test suite, and strict validation of `benchmark-digest-delivery`. Verify failures and the inherited expected-failure confirmer case are explicitly reported in the draft PR.

## Workflow follow-up

- Keep the experiment PR draft while dependent decisions remain proposed.
- Obtain a teammate review and required human decision approval before merge.
- Archive after project review requirements are satisfied and verify the living specs.
