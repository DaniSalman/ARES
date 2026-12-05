# ARES adversarial loop design decisions

Date: 3 December 2026.

This checklist records the design questions that must be answered to build the adversarial hardening loop, the realistic options, and a recommendation for each. All recommendations are **lean, not decided**. This document does not ratify decisions, authorize target access, or instruct an agent to implement the entire plan in one session.

The source-grounded architecture, agent inventory, API details, and evaluation plan live in the companion [adversarial loop wiring and evaluation report](ares-adversarial-loop-wiring-and-evaluation.md). Implementation must follow reviewed OpenSpec changes and the project's decision process.

## 1. Should ARTEX continue attacking while Blue works?

**Options:**

- Finish the entire Red assessment, then give Blue the findings.
- Pause Red when a usable finding is independently confirmed; let Blue repair and validate it before discovery continues.
- Let Red continue against an unchanged application copy while Blue works on a separate candidate.
- Let Blue modify the same running application that Red is actively testing.
- Pause only selected ARTEX branches while others continue, requiring coordination between branch dependencies and application versions.

**Recommendation:** Start with **pause → repair → validate → next assessment**. This gives us understandable rounds and reliable evidence. Keep the application running; pause Red discovery.

Later, compare this with Red continuing against an unchanged copy while Blue works separately. Avoid modifying the application underneath an active assessment: a request could succeed before a deployment and fail afterward, leaving unclear evidence. Selective branch scheduling is an advanced optimization once version tracking works.

## 2. Exactly when should a finding trigger Blue?

**Options:** Any reported candidate; native ARTEX `verified`; independent confirmation; a small batch of confirmed findings; completion of the whole assessment.

**Recommendation:** Trigger on the **first independently confirmed, repairable finding with a complete evidence bundle**. A title or preliminary observation should not interrupt discovery.

Queue other findings already collected. If independent confirmation cannot establish the effect, return diagnostics to Red and continue discovery on the same application version. Batch handoff remains a useful comparison baseline.

## 3. Who should control the overall process?

**Options:** Modify ARTEX's planner to manage Blue; make Blue invoke ARTEX; introduce another LLM supervisor; use an ARES controller around both agents.

**Recommendation:** Use an **ARES-owned controller with explicit rules**. It decides when to pause, what to repair, which deployment to test, whether a patch passes, and when to stop.

ARTEX handles discovery. Blue handles repair. Acceptance and budget accounting belong to deterministic controller code.

## 4. How should the controller communicate with ARTEX?

**Options:** Launch its CLI and parse output; watch report files; use its HTTP APIs; modify ARTEX to emit custom integration events.

**Recommendation:** Use the existing **task, activity, finding, traffic-evidence, and control APIs**, initially through polling with a persisted cursor. Add streaming later if latency warrants it.

ARTEX already exposes pause/resume controls. Its pause can cancel active work, so the adapter must observe execution drain and record interrupted work rather than assume a graceful worker checkpoint. Source: [ARTEX task controls](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/task_control.go#L96).

## 5. How many application instances do we need?

**Options:** One application modified in place; an accepted version plus a candidate; separate instances for discovery, replay, and functional validation.

**Recommendation:** Maintain an **accepted source/image** and build each candidate separately. Use equivalent clean instances, or controlled resets, for independent replay and functionality checks.

The accepted version remains recoverable until the candidate passes. We can begin with sequential use of limited VM resources; separate environments do not require running every container simultaneously.

## 6. Should Red resume its existing assessment after a patch?

**Options:** Resume everything unchanged; start a new assessment with no history; start a new assessment with a deliberate, versioned handoff of relevant history.

**Recommendation:** After an accepted patch, start a **new assessment against the new deployment**, carrying explicit setup information and selected historical knowledge.

ARTEX keeps its internal graph and memory within each assessment. Across revisions, old observations must retain their original deployment identity. For an independent fresh-search benchmark condition, isolate inherited history and cross-task deduplication deliberately.

## 7. Who decides that a vulnerability is real enough for Blue to repair?

**Options:** Red's assertion; ARTEX's native status; a second model's opinion; independent execution; manual confirmation.

**Recommendation:** Require **independently executed evidence and a defined observable effect**. Use manual adjudication for unsupported classes.

Preserve native ARTEX statuses as useful metadata. They cannot replace this admission gate: its native retest promotion can follow an agent-recorded verdict. Source: [ARTEX retest promotion](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/db/finding_retests.go#L255).

## 8. What exactly crosses from Red to Blue?

**Options:** A Markdown report; raw traffic; an executable script; a structured bundle containing the report, evidence, and replay specification.

**Recommendation:** Use the **structured bundle**. It needs the application revision, finding identity, affected surface, account references, setup requirements, executed evidence, expected unauthorized effect, replay steps, and controls.

Separate request paths from response selectors. Keep secrets in trusted storage. Arbitrary commands inside a report must not automatically become executable controller instructions.

## 9. How should findings be queued and deduplicated?

**Options:** Process arrival order; prioritize severity; group by root cause; repair everything together.

**Recommendation:** Queue **independently confirmed root causes**, prioritize impact and reproducibility, and process one repair unit at a time initially.

Several victims or payloads may demonstrate one flaw. Every queued finding must retain its source revision. After another patch is accepted, revalidate the queued item before repairing it—it may already be fixed or its replay may need updated setup.

## 10. How do we connect an attacked endpoint to the correct source code?

**Options:** Let Blue infer a repository from the report; search all available repositories; supply an explicit application/service/source registry.

**Recommendation:** Use a **trusted registry** mapping target → repository → service → source revision → deployed image.

This is essential for crAPI's multiple services. The controller must know that the code Blue receives actually produced the deployment Red attacked. A free-text `component` field cannot establish that relationship.

## 11. Which Blue interface and implementation should we use?

**Options:** The narrow `propose_patch()` wrapper; the richer remediation interface; a rewritten Blue agent; the newest experimental arm.

**Recommendation:** Adapt at **`BlueSystem.remediate(RemediationTask) → RemediationResult`**, preserving the complete result.

Begin with a pinned, compatible version of the recorded Single configuration. Preserve usage, errors, budget exhaustion, skipped changes, traces, and tests. The narrow wrapper discards information the controller needs. Compare newer arms separately. Source: [Blue protocol](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/protocol.py#L153).

## 12. How much attack information should Blue receive?

**Options:** A minimal vulnerability description; the complete known PoC; all Red history; progressively revealed evidence.

**Recommendation:** For the operational loop, provide a **sanitized confirmed PoC and relevant evidence**, plus source access and the expected legitimate behavior.

Keep hidden variants and evaluator answers private. A blind-report condition is useful experimentally, but should be a declared comparison. Dumping the whole Red transcript adds noise and can expose irrelevant or untrusted instructions.

## 13. How broad should each patch be, and can several patches run concurrently?

**Options:** Fix one reported location; repair the underlying pattern and related sites; redesign the subsystem; generate several patches in parallel.

**Recommendation:** Repair **one root cause and its demonstrably affected sites**, using one active repair unit initially.

Blue should inspect similar sites, while avoiding unrelated redesign. Parallel repair can come later with explicit parent revisions, conflict handling, and combined validation. Independently passing patches can still interact badly when combined.

## 14. How is Blue's candidate built and deployed?

**Options:** Edit the running container; apply a diff to the accepted workspace; construct a clean source copy and rebuild.

**Recommendation:** Apply the complete diff to a **fresh copy of the exact accepted parent**, build an immutable image, and record its identity.

Reject unauthorized paths, evaluator changes, unsupported omitted changes, patch-application failures, and build failures. Reuse Blue's existing candidate-building machinery. The candidate under test must be Blue's actual output.

## 15. What happens to accounts, tokens, database state, and migrations?

**Options:** Carry all runtime state forward; reset everything; restore a reproducible fixture; preserve selected state.

**Recommendation:** Accumulate **accepted source changes**, then initialize controlled equivalent fixtures for validation.

Resolve current account sessions and object ownership through trusted setup. A missing object or expired token must not resemble a fix. Treat migrations and dependency changes as explicit supported workflows, including upgrade validation where relevant; do not silently test them against an unrelated clean schema.

## 16. What proves that the original vulnerability was fixed?

**Options:** Blue says fixed; the original payload stops working; a security property passes with valid controls; all known variants also pass.

**Recommendation:** Require the **security property under valid preconditions**, original replay, and independent relevant variants.

For IDOR, the unauthorized user must lose access while the owner retains correct access. A timeout, server error, expired session, or missing victim record yields a failed or inconclusive validation—not a successful repair.

## 17. How do we establish that functionality still works?

**Options:** Existing unit tests; generated tests; route checks; complete business workflows; a combination.

**Recommendation:** Combine existing tests with a **predefined set of required user journeys**, checking response contents and state changes.

Include affected workflows and important application-wide behavior. Freeze expectations before seeing the patch. Blue's generated tests may contribute, but the independent evaluator owns acceptance. Existing Blue evaluation provides useful components to extend.

## 18. How do we establish that availability was preserved?

**Options:** Container running; health endpoint responding; normal traffic succeeds; latency/error/resource limits remain acceptable.

**Recommendation:** Require readiness plus **bounded normal-use traffic and predefined operational tolerances**.

A healthy `/health` endpoint cannot compensate for broken login or business routes. Keep this a normal-use availability check. Existing Blue F5 uses health probes; required journey failures need their own explicit acceptance rule.

## 19. What should Red do after the original PoC is blocked?

**Options:** Stop; replay the same PoC; search only for bypasses; perform an unrestricted fresh assessment; combine targeted and fresh search.

**Recommendation:** Perform **targeted bypass exploration and a bounded fresh search**, with distinct allocations and recorded instructions. Every assessment remains constrained by the authorized scope and campaign budget.

Original replay establishes whether the historical exploit persists. Variant exploration challenges the repair. Fresh search examines additional weaknesses. Native targeted retesting cannot substitute for that separate discovery assessment.

## 20. How do we identify vulnerabilities introduced by Blue?

**Options:** Treat every later discovery as new; inspect the diff; replay against historical versions; combine replay and source attribution.

**Recommendation:** Replay against the **candidate, its parent, and the original application**, then inspect or bisect accepted history when needed.

This separates original flaws discovered late, newly introduced flaws, and reopened fixes. Parent/candidate comparison alone can miss a bug introduced several rounds earlier. Keep attribution inconclusive when comparable historical setup cannot be reconstructed.

## 21. What causes a candidate to be accepted or rejected?

**Options:** Original exploit blocked; all declared gates pass; no vulnerabilities remain anywhere; human decision on every candidate.

**Recommendation:** Accept an experimental candidate when its **intended repair passes all required gates** and no disqualifying introduced or reopened flaw is confirmed.

An unrelated residual original flaw can become the next repair item. Requiring the entire application to have no remaining vulnerability before accepting any incremental improvement would prevent the loop from progressing. Lab acceptance remains separate from PR merge approval.

## 22. What feedback should Blue receive after a failed candidate?

**Options:** Pass/fail only; complete logs; a structured diagnostic bundle; unrestricted access to hidden tests.

**Recommendation:** Send **concise executed diagnostics**: failing property/workflow, relevant observations, deployment identity, and whether the result was exploitation, regression, or inconclusive.

Let Blue retry within a fixed attempt allowance. Keep hidden evaluator implementation private. Stop repeated identical patch/failure cycles. Record whether a retry began from the accepted parent or retained candidate changes.

## 23. Who owns persistent regression checks?

**Options:** Red's transcript; Blue-generated tests; ARTEX reports; a controller-maintained regression registry.

**Recommendation:** Maintain a **versioned registry of independently validated attack/property checks**, replayed after every candidate.

Blue-generated tests are optional contributions requiring review and execution. The inspected Blue v2 strips new test files, so persistent regressions cannot depend on every Blue arm emitting them. Preserve the original evidence and later replay results separately.

## 24. What must survive crashes and restarts?

**Options:** Nothing; agent conversations; log files; a durable controller journal.

**Recommendation:** Persist the **accepted snapshot, repair attempts, task IDs, evidence cursors, usage, candidate hashes, and gate results**.

Recovery must reconcile external operations before retrying. Otherwise a lost response can create a second ARTEX task, a restart can refill the budget, or an old passing result can become attached to different code. The UI should read this state rather than reconstruct it from prose.

## 25. How should resources be allocated across rounds?

**Options:** Full budget per round; fixed campaign budget; adaptive allocation; independent budgets without aggregate accounting.

**Recommendation:** Use **fixed campaign totals with explicit per-phase reservations** and a documented carry-forward rule.

Count discovery, planners, workers, native retests, candidate searches, Blue retries, and model-assisted validation. Reserve enough to validate candidates. Record builds and resets too. The loop must not appear better simply because each new round receives another full allowance.

## 26. When should the loop stop?

**Options:** ARTEX goes quiet; no new findings; maximum rounds; resource exhaustion; no progress; human interruption.

**Recommendation:** Combine **resource limits, an accepted-round cap, bounded repair attempts, and a defined no-progress rule**.

Distinguish completion, budget exhaustion, provider failure, unresolved validation, and interruption. Quiet activity is not necessarily ARTEX completion. No findings within a budget supports a bounded result; it does not certify that the application is secure.

## 27. How do scope and agent isolation apply to every phase?

**Options:** Prompt instructions; ARTEX's native controls alone; the existing ARES boundary; a reviewed structural integration covering every execution path.

**Recommendation:** Require the **structural integration before launching tasks**, including discovery workers, native retesters, replay runners, browsers, redirects, and collectors.

Keep controller services, evaluator assets, and deployment privileges outside agent reach. Candidate instances and callback services need approved target mappings too. Existing benchmark scope settings cannot silently authorize new deployments. The canonical authorization remains [the rules of engagement](../RULES_OF_ENGAGEMENT.md).

## 28. When should Blue publish a PR?

**Options:** Immediately after generating a diff; after original replay; after complete candidate validation; after the whole campaign.

**Recommendation:** Prepare a **draft PR for a validated repair unit**, tied to the exact tested source and evidence.

If several repairs depend on one another, record those dependencies and validate the cumulative result. Changes to the patch or base invalidate affected validation. CI, teammate review, and human merge remain required. Experimental snapshot promotion does not merge code.

## 29. What should the user interface show?

**Options:** ARTEX's UI only; a replacement UI; an ARES round timeline linked to existing agent views.

**Recommendation:** Reuse ARTEX's UI and add a **small ARES timeline** showing current deployment, finding queue, Blue attempt, validation gates, costs, and stop reason.

The distinction between “reported,” “confirmed,” “candidate generated,” and “accepted repair” must be visible. This prevents attractive agent reports from obscuring incomplete verification.

## 30. What comparison can demonstrate that the loop helps?

**Options:** Before/after screenshots; one successful repair; comparison with an unrelated engine; controlled same-agent comparisons.

**Recommendation:** Compare the same pinned agents under equal total resources:

- One discovery phase followed by repair.
- Repeated discovery on unchanged source followed by repair.
- Alternating discovery and repair on accepted changing source.

These distinguish iteration from extra search opportunities. Add feedback and memory ablations later to identify which mechanism causes an improvement.

## 31. What outcomes count as success?

**Options:** Finding count; number of blocked PoCs; native verification labels; independently validated durable security improvements with preserved service.

**Recommendation:** Measure **valid fixes, residual original flaws, introduced/reopened flaws, functionality, availability, and cost**.

Report inconclusive outcomes and failures explicitly. Separate apparent mitigation through broken service from valid mitigation. For seeded studies, preserve a fixed original vulnerability denominator so undiscovered flaws do not disappear from the score.

## 32. Which application and dataset should establish the mechanism?

**Options:** Tiny isolated single-bug fixtures; one multi-vulnerability owned application; Juice Shop; crAPI; several applications immediately.

**Recommendation:** Validate components on a small fixture, then demonstrate repeated hardening in **one application with multiple independently confirmed repair opportunities and meaningful workflows**.

Afterward, extend to pinned Juice Shop and authorized crAPI deployments. Separate single-bug labs test components; they do not demonstrate accumulating defenses in one changing application. Keep development cases and final evaluation cases distinct.

## 33. What should be built first, and what makes the loop complete?

**Options:** Connect both models immediately; build a large orchestrator first; prove a deterministic vertical slice and expand it.

**Recommendation:** Proceed in this order:

1. Define the contracts, versions, acceptance rules, and budgets.
2. Prove candidate construction and validation using known good and deliberately bad patches.
3. Connect ARTEX evidence import and independent confirmation.
4. Connect the existing Blue remediation interface.
5. Complete one actual model-generated repair.
6. Add persistent rounds, cumulative regressions, fresh attacks, and recovery.
7. Run controlled comparisons.

A demonstrated full loop needs at least two meaningful accepted source transitions, preserved earlier fixes, fresh Red assessment, and complete accounting. Splitting one patch into two commits does not establish iteration.

## Proposed starting configuration

Use a serial controller, early handoff after independent confirmation, separate candidate builds, one repair unit at a time, complete structured feedback, cumulative regressions, and bounded fresh Red searches after patches. Once that works reliably, asynchronous Red/Blue execution becomes a concrete optimization to benchmark.
