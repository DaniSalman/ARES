# Proposal

## Why

ARES's existing A/B command changes both the loop implementation and memory. A controlled live comparison on Kali is needed to measure whether delivering the graph digest improves the same SDK engine's results on the same Juice Shop objective.

## What Changes

- Add an explicit digest-delivery switch to the SDK context builder. Both arms record the graph and receive the same recent-message window.
- Add a dedicated live digest benchmark runner and CLI entry point. Preserve the existing engine-comparison command.
- Run paired trials against independently reset local Juice Shop states using the same identities, briefing, model configuration, and step limit. Alternate arm order.
- Score View Basket against an independently recorded challenge-state transition and report the intrinsic confirmer verdict separately, including disagreements and inconclusive runs.
- Record source revision, image ID/digest, model, budgets, timings, first-confirmation step, and per-trial outcomes. Export a sanitized report.

This is a v1 measurement change. Planner/worker orchestration, Blue, other vulnerability classes, confirmer changes, digest-content tuning, and provider/model comparisons are outside this change. Existing scope checks constrain every target request. No target host is added.

## Capabilities

### New Capabilities

- `digest-ablation`: controlled SDK digest-delivery comparison and live paired-trial reporting.

### Modified Capabilities

None. The repository has no archived capability specs. This change depends on the unarchived DAG and contact-evidence changes.

## Impact

Touches `src/ares/red/sdk_engine.py`, `src/ares/eval/`, `src/ares/cli.py`, targeted harness tests, and a benchmark record. Runs on the authorized Kali VM with its existing LiteLLM DeepSeek configuration. Credentials remain remote. A reviewed target reset arrangement and a human-reviewed proposal precede implementation and the live campaign.
