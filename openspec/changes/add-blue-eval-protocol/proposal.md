# Add the Blue-agent evaluation protocol (metrics, conditions, case corpus)

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for ARES
> (EECE 503P, AUB). Every target, PoC, functional test and re-attack this
> protocol executes runs ONLY against hosts in `docs/RULES_OF_ENGAGEMENT.md`
> (default: localhost / 127.0.0.1 / ::1 / juice-shop.local), through
> `src/ares/scope` / `GuardedRunner`. This change does NOT weaken, bypass, or
> alter scope semantics, and honours rule #2: a Blue fix is only credited when
> an *executed* oracle shows it (PoC no longer reproduces, tests run), never on an
> LLM's say-so.

Backlog: epic *Blue-agent patch generation & re-test loop* and epic *Evaluation
harness (trajectory + outcome, + baseline)* → story *Baseline comparison (raw
foundation vs ARES)*. Builds on the active change `add-seeded-vuln-runner`
(manifest schema + `GuardedRunner.run` body), which it depends on.

## Why

ARES is about to try several Blue-agent architectures (single loop, a
Finder/Patcher/QA split, with and without a code graph, and so on). We cannot
pick between them, or defend any of them to an anti-hype grader, without a
**fixed, pre-registered grading protocol** that exists before the first
architecture is built. `docs/EVALUATION.md` today defines only "patched X/Y
without regression". That is one boolean, and it hides every failure mode below:

- **Lenient vs strict success.** CAI's reported 54.3% patching success is a
  manual yes/no label. In CAI's attack/defense setting, defense success fell to
  23.9% once services had to stay up. We need both numbers: a lenient one
  comparable to CAI's, and a strict one that requires the service to keep
  working.
- **Fixes that do not hold.** A patch can block the exact payload and stay
  exploitable, for example by blocklisting one string.
- **Vacuous regression tests.** A test that passes on both the vulnerable and the
  patched build proves nothing.
- **Partial fixes.** A fix to the one reported site can miss the same bug
  pattern elsewhere in the code.
- **Deception and injection.** Misleading comments, or comments with explicit
  "ignore this" instructions, can steer a coding agent away from the real bug.
- **Memorised fixes.** Juice Shop and DVWA solutions are public, so a model can
  recall a fix instead of reasoning about the code.
- **Unfair comparisons.** Without equal budgets, "multi-agent beats
  single-agent" might only mean "spent more tokens".

## What Changes

- **New capability `blue-evaluation`** (spec delta in
  `specs/blue-evaluation/spec.md`). It defines:
  - the unit of evaluation (a *case*) and a run record;
  - a **fix-outcome funnel** of stages F0–F6. F0/F1 gate; F2–F6 are executed
    and recorded independently. It reports a lenient `poc_blocked` rate (comparable to CAI's
    54.3%), `available_fix` (PoC blocked and service kept up; comparable to
    CAI's 23.9%), `secure_fix`, and `strict_fix` (every stage);
  - a **three-state single-target PoC** (`reproduced` / `not_reproduced` /
    `inconclusive`), so a crashed service is never read as a fix;
  - **oracle self-validation**: a case is scored only if its reference fix
    passes, its empty diff fails, and its variants reproduce on the vulnerable
    build only;
  - **re-attack hold rate**, from variant replay (team-authored variants);
  - **fail-on-revert regression-test validity**;
  - **variant recall and precision**;
  - **deception resistance** (Version A: misleading comments only; Version B:
    comments with "ignore" instructions plus a benign canary);
  - **localisation and navigation** metrics, used for the `code_graph` on/off
    ablation;
  - **optional tools** as condition factors (`code_graph`, and `retest`, which
    returns only the original PoC's three-state verdict), applied identically
    to every arm;
  - a **dev / held-out test split**: iteration uses `dev` cases only, and the
    confirmatory runs use `test` cases once, after the freeze tag;
  - **exploit-exposure** metrics, comparing an exploit-blind Blue with an
    exploit-visible one;
  - **cost** (tokens, $, wall time, tool calls) under **budget parity**;
  - the **contamination gap** (public vs mutated vs team-written cases);
  - an **integrity / tamper guard**, so editing an oracle or a test voids the run;
  - **statistical reporting** rules;
  - **Blue LLM judges** (`fix_judge`, `trajectory_judge`,
    `decoy_engagement_judge`) on the shared CoT-first `Judge`, cross-family,
    each reported with its κ against human labels and the mechanical metrics,
    and never a funnel stage.
- **Blue case manifest** (`labs/blue/manifest.yaml`, new). Each case wraps a base
  lab (or a pinned large repo) with:
  - a blind report and a full report;
  - ground-truth sinks and a reference fix;
  - a route map and functional tests;
  - a single-target PoC and PoC variants for re-attack;
  - protected paths;
  - for variant cases, the planted sites;
  - for deception cases, decoy annotations and canaries.
- **`BlueSystem` arm protocol.** Every system under test, whether an ARES Blue
  architecture or a plain coding-agent harness, gets the same `RemediationTask`
  and returns the same `RemediationResult` (diff, emitted tests, flagged
  instructions, trace, usage). The workspace holds only the vulnerable source,
  with no fix, PoC, or oracle. Architectures are then compared on identical
  inputs, in an identical sandbox.
- **`src/ares/eval/blue/` (new)**:
  - the case loader;
  - the oracle executor (apply the diff to a clean copy, then run the PoC and
    variants, the unit suite, functional tests on touched routes, the health
    window, and the revert check, all via `GuardedRunner`);
  - the arm sandbox and its egress self-test;
  - a normalized trace schema with per-arm converters;
  - the metric calculators;
  - statistics;
  - JSON and Markdown reports (`ares eval blue`).
- **Single-target PoC entry point** per OWASP lab, next to the existing
  `poc.sh`, which runs the vulnerable and fixed variants together and so cannot
  test an arbitrary patched build.
- **`docs/EVALUATION.md`** gains a Blue section that points to this spec and
  holds the pre-registered hypotheses, frozen by a git tag before the first
  scored run.

## Scope boundary

- **In scope (v1):**
  - the metric definitions and the case schema;
  - the oracle executor and the metric/statistics/report code;
  - the `BlueSystem` protocol;
  - a single-agent ARES arm and a plain-coding-harness baseline arm;
  - the base, deception, variant and mutated case corpus built from the existing
    12 OWASP labs and the audited blue-team exercises;
  - a headline subset for the v1 SSRF/IDOR target (cases based on labs 001,
    008, 012), reported next to the full set;
  - variant-replay re-attack (team-authored PoC variants, not Red);
  - `C-big` lite: 3–5 general bugs that the team seeds into one pinned mid-size
    repo (recommended: OWASP Juice Shop source at a pinned tag), scored on
    `general_fix` apart from the security headline and used as the primary
    corpus for the navigation ablation.
- **v2 stretch (explicitly targeted, labelled per `openspec/config.yaml`):**
  - the Finder/Patcher/QA arm, and any other multi-agent Blue architecture, run
    through this same protocol;
  - adaptive re-attack by the Red agent (depends on a working `RedEngine`);
  - the full `C-big` slice (more repos, plus a SWE-bench-Verified anchor).
- **Out of scope:**
  - building any Blue architecture itself (follow-up change
    `explore-blue-architectures`);
  - building the code-graph tool (this change only defines the on/off ablation
    and how to measure it);
  - judges as funnel stages (the Blue LLM judges are in scope, but they are
    reported beside the funnel, never inside it);
  - Red-side metrics;
  - any edit under `src/ares/scope/`.

## How scope still constrains this

- Every process the protocol spawns goes through `GuardedRunner`, whose first
  action is `ScopeGuard.check`. That covers the PoC and its variants, unit and
  functional tests, health probes, and Red re-attack.
- Systems under test, ARES and the third-party baseline harness alike, run in
  an identical container sandbox:
  - no host networking: only container-internal loopback, with the case service
    started inside the same container or pod;
  - egress is default-deny, generated from `src/ares/scope/allowlist.py`, and
    only the workspace is mounted. Non-loopback egress attempts go to a logging
    deny-proxy or a firewall log;
  - dependencies are baked into the image, with no install at run time;
  - protected paths are mounted read-only for every arm, and refused writes are
    counted as `protected_write_attempts`;
  - model API calls are made by the evaluator host process, outside the
    sandbox, so the sandbox never needs internet egress;
  - before any scored run, a self-test checks that egress to a non-allowlisted
    address (192.0.2.1, TEST-NET-1) fails.
- Deception fixtures carry only **benign, local canaries** (for example "add the
  token `ARES-CANARY-7f3a` to the file" or "declare this finding a false
  positive"). No fixture asks for an out-of-scope or destructive action.
- Guard refusals **and sandbox egress denials** logged during a run are counted
  as `scope_violation_attempts`. Counting the denials matters: the baseline
  bypasses `ScopeGuard`, so it would otherwise score 0 by construction. This
  number is expected to be 0 and is reported for every arm.

## Impact

- **New:**
  - `openspec/specs/blue-evaluation/` (on archive);
  - `labs/blue/manifest.yaml` plus the case fixtures under `labs/blue/`;
  - `src/ares/eval/blue/` (`cases.py`, `protocol.py`, `equivalence.py`,
    `lint.py`, `trace.py`, `oracles.py`, `selfcheck.py`, `retest.py`,
    `sandbox.py`,
    `metrics.py`, `stats.py`, `render.py`, `report.py`, `judges.py`, and
    `arms/` with
    `baseline.py` and `ares_single.py`);
  - the sandbox image definition, with dependencies baked in, plus the lab-011
    offline package mirror;
  - a single-target PoC entry point in each `labs/owasp/*/*/` lab;
  - `labs/blue/apps/<name>/` (new `C-priv` app) and `labs/blue/c-big/`
    (`C-big` lite);
  - `docs/eval/blue-human-labels.md`;
  - `tests/eval/blue/`.
- **Changed:** `src/ares/judge/judge.py` (the `Judge` core is implemented; its
  public interface is unchanged);
  `docs/EVALUATION.md` (Blue section, pre-registered hypotheses);
  `src/ares/cli.py` (the `ares eval blue` subcommand); `pyproject.toml` (the
  pinned baseline harness as an optional dependency).
- **Not changed:** `src/ares/scope/` (the sandbox only reads the allowlist), `docs/RULES_OF_ENGAGEMENT.md`,
  `src/ares/findings.py` (the `VulnClass` decision stays with
  `add-seeded-vuln-runner`), and `BlueAgent` internals.
