# Design

## Context

See [proposal.md](proposal.md). `_with_graph_digest` currently combines a digest and an eight-message tail. `run_ab` compares two different engines, shares the target across trials, and reports total steps for successful runs. The live confirmer still has a documented anonymous-control defect. An independent challenge oracle is therefore necessary for scoring this experiment.

Kali has the existing LiteLLM environment in `/home/DaniSalman/ares-dag/.env`. A small API request to its configured `deepseek/deepseek-v4-pro` model succeeded on 30 November 2026. Its `juice` container serves loopback port 3000. The operator explicitly requested preserving that instance and its progress.

## Goals / Non-Goals

Measure the incremental effect of digest delivery with the SDK runtime and graph recorder fixed. Preserve the default enabled behavior and existing engine comparison. Benchmark configuration and outcomes will be recorded so the pilot can be repeated. The proposal defines the feature boundaries.

## Decisions

### Context treatment

Add a default-enabled boolean passed through `SdkReActEngine` and `LiteLlmSdkModel` to context assembly. Compute the same recent-message suffix in both arms. Include system messages, the original objective and identity-label briefing in both arms for every turn, so removing the digest cannot accidentally remove the objective. Deliver the unchanged digest only in the enabled arm. Record graph writes identically.

Using the existing custom engine as the off arm would change the runtime as well as memory. Giving the off arm the full transcript would measure a different context policy. Those comparisons remain available separately.

### Live paired execution

Add a separate digest experiment runner in `src/ares/eval/digest.py` and a distinct CLI command. Use five trials per arm and a 40-turn limit as proposed pilot defaults. Record a finite per-call timeout, a 15-minute trial deadline, and no automatic trial retries. Report provider failures and scoring failures independently. Alternate on/off ordering by pair and initialize a fresh graph for each trial.

Create disposable containers from the exact image ID already installed for `juice`, using a dedicated benchmark name and host mapping `127.0.0.1:3001:3000`. Check that port 3001 is free before starting. Never stop, recreate, exec agent commands inside, or reset the pre-existing `juice` container. Remove only containers created and identified by this campaign. Record image identity, readiness, identity setup, and initially unsolved View Basket state before every trial. Match accounts, briefing, and initial basket setup across the two arms. Target setup actions remain harness-owned and excluded from the agent step count.

Document port 3001 as the extra local Juice Shop benchmark mapping in the rules of engagement for maintainer review. Continue using the existing host allowlist and guard. Dedicated containers avoid changing the operator's current state. Entering network namespaces would require additional administrative setup on this VM, which is unnecessary for a separate loopback port.

### Model and artifacts

Load the existing remote environment before importing model defaults. Use the same DeepSeek model and provider parameters in both arms, recording the requested and returned model names. Do not copy the `.env` or key to Windows or Git. Sync a committed source archive to a new remote directory named by its commit and verify the archive checksum. Leave existing remote ARES directories intact.

### Scoring

Read challenge state out of band before and after each trial. Success requires the selected initially unsolved challenge to become solved. Keep the intrinsic confirmer verdict as a separate observation. Record disagreements, budget exhaustion, errors, elapsed time, steps to first intrinsic confirmation, total steps, provider token usage when available, and paired wins/losses/ties. Report sample counts and Wilson intervals with the pilot's small-sample limitation. Do not infer an exact oracle-solve step from only before/after snapshots.

Keep sensitive traces and graph files locally on Kali. Produce a structured sanitized summary and a benchmark Markdown record. Measure latency and tokens directly. Report monetary cost only when supported by reliable provider metadata.

## Risks / Trade-offs

- A short View Basket task may show little digest effect. Report the result for that workload and avoid a long-horizon-memory claim.
- A nonzero baseline challenge state invalidates scoring. Refuse the trial before making model calls.
- Provider aliases may change behavior. Record the response model and experiment timestamp.
- Pair order can affect time-dependent provider behavior. Alternate order and retain each trial's timing.
- The current confirmer can misclassify an inconclusive control. Preserve its verdict and independently score the selected challenge.

## Migration Plan

Review the proposal, experiment design, and additional loopback port. Implement with the digest default enabled, validate the context treatment and target lifecycle with fakes, then sync the committed runner to Kali. Run the bounded live pilot and publish only the sanitized result. Rollback removes the optional benchmark entry point and restores the SDK's default enabled context behavior.
