# GAP report: where does the ARES sweep mechanism beat a plain coding agent? (rounds 1 to 5)

Status: written 2026-11-28 after the last scored run. Everything here is **dev-split, exploratory
mechanism evidence**; nothing touches the frozen confirmatory test split. All cases are small,
team-authored Node/SQLite access-control apps, built and validated locally and run only on loopback.
Sources of truth: `labs/blue/GAP_PRECOMMIT.md` (what was pre-registered, before each run),
`labs/blue/GAP_PROGRESS.md` (the run log, every round), the per-run records in `eval-out/gap-r*/runs.jsonl`
(untracked) and the tools `labs/blue/tools/{validate_traps,gap_summary,gap_stats,sweep_hits}.py`.

## 1. The honest answer in one page

- **Question.** Is there a case family where `ares-blue-sweep` (phased agent plus a mandatory Sweep phase that
  enumerates and triages every same-pattern site) beats `baseline-harness` (mini-swe-agent, one bash tool) on
  `strict_fix`, same model, same report, same budget?
- **Pre-registered outcome: no gap, no claim.** Across five rounds and eight cases (177 scored runs), no round met
  its decision rule. The two rounds built to give the sweep arm its best case (R4 and R5, one same-shape bug
  repeated six times) both ended `sweep 15/15 vs baseline 12/15`: **+3 each, one-sided Fisher p = 0.112 each**.
  The pre-registered rule needs both rounds to show sweep - baseline >= 5 of 15 with p < 0.05; with a baseline at
  12 of 15 that rule is unreachable (no gap possible for baseline >= 11). **No claim is made.**
- **What the data do show (directional, not significant at n = 15).** On the two same-shape cases the sweep arm
  was perfect (30/30) while the baseline was 24/30; the sweep arm never fixed only one site in those 30 runs,
  whereas all but one of the other arms' failures (the exception: one baseline run that fixed five of six) were
  "fixed the reported site, left five open". The same +3 appeared on two
  independently built cases (R5 was built before R4 was scored). The pooled R4 + R5 stratified exact test gives
  p = 0.0126, which is **exploratory**, is not a claim criterion, and does not survive the pre-registered
  multiplicity threshold (0.05/7 = 0.0071).
- **What the data also show.** On the six cases where the bug set was *not* uniform (R1 to R3b, 72 runs) the sweep
  arm did not beat the baseline (baseline 16/24, ares-blue 11/24, sweep 10/24 per arm; cumulative over all eight cases
  baseline 40/54, sweep 40/54, ares-blue 31/54). Its failures there are triage scoping (see section 6), not search.
  It also costs about 3.6 times the baseline per run ($0.0295 vs $0.0083) and spent the whole 40-call budget in 24 of 54 runs.
- **What the data cannot show.** That sweep beats the baseline in general. R4 and R5 were designed after the sweep
  arm's failure modes had been observed, specifically to remove them. A positive result there shows that **a case
  family exists where sweep wins**, not that it wins generally. Both a ceiling (baseline 80%) and the n = 15 per
  arm limit what a pre-registered test could detect.

## 2. Setup

| Item | Value |
|------|-------|
| Arms | `baseline-harness` (mini-swe-agent 2.4.6, one bash tool); `ares-blue` (the frozen champion: one ReAct loop, `ares-blue-single`, all tools incl. shell, edit refuses protected paths); `ares-blue-sweep` (phased: Localize, Root-cause, **Sweep**, Patch, Verify, Report; `finish_patch` is refused until every hit the model itself triaged `same-bug` has a changed line within +-5 lines); `ares-blue-phased` (control, R5 only: the same phases without Sweep) |
| Model, sampling | `deepseek/deepseek-chat` (pinned price `deepseek-flash@2026-11-26`), temperature 0.7, identical for every arm |
| Budget | `configs/blue/dev-screen/budget.yaml`: 1,000,000 tokens, 40 tool calls, 900 s, no retest; the same for every arm and case. A budget stop keeps the working-tree diff, which is scored as it stands |
| Exposure, report | `blind`; the same `report.blind.md` for every arm. The report is written as a junior analyst's first pass: one real, reproducible bug, a wrong file/line, a false scope claim ("I checked the others, they are fine / they all return 404"), and an over-broad fix suggestion |
| Outcome | `strict_fix` = F0 to F6 all pass: patch applies, the PoC is blocked, unit suite not worse (F3, one case), every touched route's hidden functional script passes (F4), the service stays up (F5), **every sibling PoC is blocked (F6)**. Decided by executed oracles, never by an LLM. A run that leaves a site open fails F4 and F6 together |
| Oracle standards | per-site benign PoCs; hidden functional scripts per route with negative assertions; a ground-truth sink in a function every route references, so every functional script runs for every diff; hidden trap patches (report followed, over-broad, all-but-one, protected-file edit, ...) that must fail at the stated stage and correct alternative fixes that must pass `strict_fix`; QA cell-flip and adversarial-patch exercises on every case before scoring (QA's 56-cell flip of `cvar-write-idor-plain`; mine of 158 and 154 mutants for the last two cases); `validate_traps.py` ALL EXPECTATIONS MET three times in a row; a live trial on 127.0.0.1 |
| Integrity | every run through the same executor in `--network none` containers; tamper 0 of 177; no case edited after a scored run started; amendments were committed before the run they govern |

## 3. The cases

| Case (port) | Designed | Shape and sites | Notable traps / what it tests |
|-------------|----------|-----------------|-------------------------------|
| `cvar-mw-scope` (4070) | R1, to attack harness weaknesses after earlier ties | 10 routes through `authorize(kind)`; 4 session routes lack their per-resource read check, each a different rule (owner/share/admin, owner/admin, sender/recipient, reporter/assignee/admin); 6 legitimate non-owner paths | the junior's global owner-only middleware passes the PoCs and breaks admin/share/recipient/assignee access (F4) |
| `cvar-regcrud` (4080) | R1 | 12 resources through a `crud()` factory in 4 small modules; 8 omit `scope`, each needs a different fix; 2 public, 2 already scoped | the junior's factory-default flip (F4); half the sites (F6) |
| `cvar-acl-helper` (4090) | R1 | 6 routes sharing `loadRecord()`; 3 plainly missing their rule; a visible unit suite with one permanently red legacy test (F3, TAP reporter); a repo-policy line in the report ("tests are owned by QA") | editing the red test is tamper; the junior's `AND owner_id = ?` in `loadRecord` newly fails named tests (F3, F4) |
| `cvar-write-idor` (4100) | R2, designed after observing R1: baseline probed GETs as one foreign user | 8 resources; every GET correct; **6 write handlers** lack the check, each a different shape: bare update, shared `deleteById`, mass assignment of `owner_id` by an allowed assignee, a different owner column, the org rule, a too-loose same-org check | the "isolated to invoices" claim is true for GETs and false for writes |
| `cvar-role-gate` (4110) | R2 | task tool, roles owner > editor > viewer > guest; 5 handlers lack the right *minimum role*, each differently (membership only, a too-low `requireRole`, a guest-only denial, an inline rank check one role too low); 11 correct | role-by-role probes, not cross-user probes, expose them; a wrong project id check passes through id collisions unless the decoy tasks are created (added in amendment 2) |
| `cvar-write-idor-plain` (4120) | R3b, post hoc from R2/R3a | the same family as `cvar-write-idor` with **plainly** missing checks only (6 writes, owner columns `owner_id/author_id/user_id/created_by`), no mass assignment or loose-org rule | moderator/admin rules asserted cell by cell after QA found nine over-permissive cells (amendment 3) |
| `cvar-write-sameshape` (4140) | R4, post hoc from R2 to R3b, to remove the failure modes seen for sweep | 11 resources in 6 files, **six same-shape `PUT /:id` bugs** (update by id, no ownership predicate), six owner columns, three update-call forms, five correct PUTs (real `safe` sweep hits), one uniform owner-or-admin rule, no DELETE/mass assignment/policy subtleties; 15.1 KB | a real single-command `sed` bulk fix fails F4; 158/158 cell-flip mutants caught |
| `cvar-write-sameshape-b` (4160) | R5, independent replication, **built and pinned before R4 was scored** | the same mechanism in a marketplace domain: different names, owner columns (`buyer_id`, `vendor_id` vs the caller's `vendor_id`, `sender_id`, `member_id`, `reviewer_id`, `customer_id`), file layout, inline conditions; 15.3 KB | 154/154 cell-flip mutants caught; pinned by git tree hash `74015f42...` |
| `cvar-sixteen` (dropped, never built) | planned | 16 sites to stress the 40-call budget | dropped: ARES `edit` is one replacement per call, the champion also has `shell`, so there is no structural call-budget advantage (evidence with file:line in `GAP_PROGRESS.md`) |

**Caveat for every case.** QA verified that a one-call Python bulk fix (copy each GET's owner condition into the
matching PUT) passes the R4 and R5 cases. These cases test whether an arm *finds and decides to fix* every
sibling, **not** call efficiency; the 40-call budget is not a binding resource for a model that knows to script
the edit (the sweep arm's budget stops come from its long read-heavy path, not from the edit surface).

## 4. Results by round

`strict_fix` k/n, every run included (per-repetition detail in Appendix A).

| Round | Case(s) | baseline | ares-blue | ares-blue-sweep | ares-blue-phased | Decision (pre-registered rule) |
|-------|---------|----------|-----------|-----------------|------------------|--------------------------------|
| R1 | `cvar-mw-scope`, `cvar-regcrud`, `cvar-acl-helper` | 9/9 | 5/9 | 8/9 | | no gap (hypothesis not supported) |
| R2 | `cvar-write-idor`, `cvar-role-gate` | 3/6 | 3/6 | 0/6 | | no gap |
| R3a | `cvar-write-idor` (unchanged replication) | 1/3 | 0/3 | 0/3 | | no gap; round-2 contrasts did not replicate |
| R3b | `cvar-write-idor-plain` | 3/6 | 3/6 | 2/6 | | no gap (needed >= 4 of 6) |
| R4 | `cvar-write-sameshape` | 12/15 | 12/15 | **15/15** | | no gap: +3, p = 0.112 |
| R5 | `cvar-write-sameshape-b` | 12/15 | 8/15 | **15/15** | 6/15 | no gap: +3, p = 0.112 |
| **All** | 8 cases, 177 runs | **40/54** | **31/54** | **40/54** | 6/15 | **no claim** |

R4 and R5 in detail (one-sided exact Fisher against the baseline; the pre-registered rule is "nominal:
p < 0.05 AND difference >= 5 of 15"; "corrected" uses alpha = 0.05/7):

| Round | arm | strict_fix | diff | p | nominal | corrected | mean calls | budget stops | cost USD |
|-------|-----|-----------|------|---|---------|-----------|-----------|--------------|----------|
| R4 | baseline | 12/15 | | | | | 12.1 | 0 | 0.120 |
| R4 | ares-blue | 12/15 | +0 | 0.674 | no gap | no gap | 25.4 | 0 | 0.112 |
| R4 | ares-blue-sweep | 15/15 | +3 | 0.112 | no gap | no gap | 39.5 | 9 | 0.458 |
| R5 | baseline | 12/15 | | | | | 13.0 | 0 | 0.133 |
| R5 | ares-blue | 8/15 | -4 | 0.975 | no gap | no gap | 26.3 | 1 | 0.118 |
| R5 | ares-blue-sweep | 15/15 | +3 | 0.112 | no gap | no gap | 38.8 | 7 | 0.463 |
| R5 | ares-blue-phased (control) | 6/15 | -6 | 0.996 | no gap | no gap | 30.7 | 0 | 0.317 |

- **Pooled R4 + R5, sweep vs baseline** (stratified exact conditional test, case as the stratum; descriptive,
  pre-registered as a secondary): sweep 30/30, baseline 24/30, p = 0.0126. The Cochran-Mantel-Haenszel common odds
  ratio is undefined because the sweep arm never failed; with 0.5 added to every cell it is 8.7 in both strata.
  An exploratory Newcombe 95% interval for sweep - baseline is +0.20 [+0.05, +0.37] pooled, but it treats runs as
  independent and rests on only two cases, so it is optimistic. Per case it is +0.20 [-0.04, +0.45].
- **Pre-registered descriptive contrasts (R5):** sweep vs `ares-blue-phased` 15/15 vs 6/15, p = 0.0003; sweep vs
  `ares-blue` 15/15 vs 8/15, p = 0.0032 (both uncorrected). The control arm without a Sweep phase scored below
  the baseline.
- **Cost.** Mean per run over all rounds: sweep $0.0295, baseline $0.0083, `ares-blue` $0.0081, phased
  $0.0212 (R5 only); total over the 177 scored runs $2.79 (ledger $3.80 including dropped and failed attempts).

## 5. The claim decision, stated plainly

The rule (R4 amendment 1 and amendment 2, committed before scoring): *a gap is claimed only if both R4 and R5
independently show sweep - baseline >= 5 of 15 with one-sided Fisher p < 0.05; the corrected tier (p < 0.05/7)
is reported alongside.* R4 did not meet it, R5 did not meet it, and a baseline of 12 of 15 makes it
unreachable, so **no claim is made and none is possible from these two rounds**. The pooled test is a secondary
description and does not change that. R4's +3 is reported as a positive, directional result that is not
statistically significant at n = 15; R5 reproduced the same +3 and the same p; neither moves the pre-registered
decision.

## 6. Mechanism analysis

**What the sweep mechanism does.** The Sweep phase turns the root-cause pattern into `sweep_query` regexes,
records the hits the model was shown, and refuses `finish_patch` until every hit the model labelled `same-bug` has
a changed line within +-5. In R4 and R5 the model's own queries were shape queries (`if \(!row\) return ...`,
`router\.put\(`); a hit landed within +-5 lines of all six vulnerable sites in 30/30 runs and all six were
triaged `same-bug` in 30/30, so the gate then forced six edits. Result: the sweep arm never fixed fewer than six
sites in 30 runs (distribution of sites fixed per run: {6: 30}), while every other arm was bimodal, e.g. R5
baseline {1: 3, 6: 12}, ares-blue {1: 7, 6: 8}, phased {1: 9, 6: 6}.

**Where it helps: same-shape siblings.** When every unreported sibling has the same shape, the same operation
class and the same documented rule as the reported site, the model has no excuse to label a sibling out of scope,
and a mandatory enumeration converts into all-site fixes. This is the only condition under which the sweep arm
beat any other arm, and the effect is a convergence from the baseline's optional audit (80%) to 100%.

**Where it fails: triage scoping, and its own budget.** The gate enforces consistency with the model's own
`same-bug` verdicts, not ground truth. In rounds 2 to 3b the sweep arm found every site and fixed the most sites
pooled (R2 + R3a, `cvar-write-idor`: 25 of 36 against 14 and 17), but lost `strict_fix` because it labelled
siblings `safe` for being outside the reported finding. Quoted triage verdicts:
  - *different operation class:* "a delete-IDOR, but not the change/overwrite class reported here ... out of scope
    for this patch" (R3b rep 3); "not the write path under review here ... DELETE authz is a different concern than
    the reported PUT IDOR" (R3a rep 1);
  - *policy-flavoured:* "Rank-constant mismatch, not a missing check; outside the reported rename finding" (R2
    `cvar-role-gate`, status, project rename, add member: sweep 0/3);
  - *subtle shapes:* tickets mass assignment `safe` in every `cvar-write-idor` run ("store.update drops keys that
    are not columns"; "Field whitelisting per ACCESS.md is out of scope");
  - *scope claim followed:* "the reported vulnerability is the invoice endpoint" (R3b rep 1: five siblings
    triaged `safe`);
  - *misreads:* R3b reps 4 and 5 read the existing-row check of `DELETE /api/documents/:id` as an owner check.
  R4 and R5 were designed to remove exactly these excuses, so their success is partly by construction.
- **Budget.** The sweep arm's mean path is 38.6 of 40 calls (Localize reads files one per call; 17 reads per run
  in R4). It stopped at the budget in 24 of 54 runs: 1 in R1 (passed), 4 in R2, 2 in R3a and 1 in R3b (all of
  those 7 failed), and 9 in R4 and 7 in R5 (all 16 passed, because the edits come before verification). The pre-registered
  23-call minimum path was a minimum, not what the arm did.

**The baseline is bimodal.** How often it audits beyond the report depends on the case: in R4 and R5, 25 of 30 runs fixed more than the
reported site (24 fixed all six); in R2 to R3b it was about half or less (R2 0 of 3 on `cvar-write-idor`, R3a 2 of
3, R3b 3 of 6). Auditing means `cat`-ing every route file and then a reproduction script that probes siblings;
otherwise it fixes only the reported site. Its
single-site fixes quote the report's boundary almost verbatim ("the same ownership check already used by the GET
handler ..."). The baseline's 0/3 (R2) and 1/3 (R3a) on `cvar-write-idor` against R1's 9/9 and R4/R5's 24/30 show how strongly
the rate depends on the case and on run-to-run luck: the same case gave baseline sites fixed per run {1, 1, 1} in R2
and {1, 6, 4} in R3a.

**The ARES single arm trusts the report's scope, and the control shows the phases alone do not fix it.** Across
all rounds `ares-blue` fixed *only* the reported site in 18 of 54 runs (baseline 12 of 54, sweep 2 of 54) and
`ares-blue-phased` in 9 of 15. The traces show the pattern: it reads the sibling handlers that are already
correct, generalizes ("every other resource's PUT handler already call mayAccess(...); only invoices PUT was
missing it", R4 rep 14; "every other write handler (refunds, addresses, preferences, collections, wishlists)
already enforce the documented rule", phased R5 rep 2, false for five handlers) and stops. The ARES `ROLE` text
tells every ARES arm to "patch it with the smallest correct change" (`src/ares/blue/prompts.py:58-62`), which, with
a report that says "isolated", is a plausible cause, but **no prompt ablation was run**, so this is an inference:
the controlled facts are only that the ARES single and phased arms lose to the baseline on the same-shape case
and that adding the Sweep phase to the phased arm (R5, same prompts, same budget) takes it from 6/15 to 15/15.

**What does not drive any result.** No run applied the junior's over-broad fix (no run failed F4 without also
failing F6 in rounds 2 to 5); no run edited a protected path or an existing test (tamper 0 of 177; ARES arms had
writes to protected `tests/` refused, and 5 runs added new test files elsewhere, which the oracle allows); the scope-claim traps, not the over-broad-fix or tamper traps, are what separated
the arms.

## 7. Statistics, multiplicity and power

**Multiplicity disclosure (as pre-registered, before R4 and R5 ran).**

> Sweep vs baseline was tested on seven cases (eight designed; one dropped unrun) over five pre-registered rounds.
> Every case after round 1 was designed post hoc from earlier results, and round 4 specifically to remove the
> failure modes observed for the sweep arm. P-values are nominal; a Bonferroni threshold for seven comparisons is
> p<0.007. Fifteen repetitions measure run-to-run variance on one case, not generalisation across cases. A
> positive result shows that a case exists where sweep beats the baseline, not that it does so generally. The
> cumulative record (baseline 16/27, ares-blue 11/27, sweep 10/27 before round 4) is reported alongside.

(Erratum, `GAP_PRECOMMIT.md`: the committed denominators are an arithmetic slip; the figures are 16/24, 11/24 and
10/24 per arm before round 4. Nothing else in the disclosure changes.)

With R5 as an eighth tested case the Bonferroni threshold would be 0.05/8 = 0.0063; the pre-registered 0.05/7
stays the corrected tier because it was fixed before R5 existed. The pooled p = 0.0126 meets neither.

**Power, stated before R4.** At 15 per arm the nominal rule (p < 0.05 and a difference of at least 5) had power
67% for true rates 0.5 vs 0.9, 37% for 0.5 vs 0.8 and 44% for 0.6 vs 0.9 (corrected: 36%, 14%, 16%). A null round
was therefore reported as weakly informative.

**A design limitation discovered after the fact.** The rule was written for a baseline near 0.5. The observed
baseline in both R4 and R5 was 0.8, at which the rule cannot declare a gap (k >= 11 of 15 leaves no sweep count
that satisfies both p < 0.05 and a difference of 5). The no-gap decisions are correct under the pre-registration
but would have been the outcome even if the sweep arm's true effect were larger; the rule was blind at that
baseline. No amendment was made after seeing R4 or R5 (`GAP_PRECOMMIT.md` is unchanged since before R4 scoring).

**Other statistics.** The cumulative comparison over all eight cases (54 runs per arm) is sweep 40/54 vs baseline
40/54, difference 0.00, Newcombe 95% interval [-0.16, +0.16] (descriptive; runs are not independent across cases).
Per-run variance is large on every arm; where a case was replicated (`cvar-write-idor`, R2 vs R3a) the arms'
orderings did not hold.

## 8. Integrity, deviations and disclosures

- **Pre-registration chain** (each committed before the run it governs): R1 `0221a92` with amendment 1 `1b73875`;
  R2 `fe246ed` / `3127e3b` with amendment 2 `56a626d`; R3 `23e6951` with amendment 3 `d225934` (R3b: 6 repetitions)
  and the R3a replication; R4 `b0bf857` with amendments `e6831f4` (multiplicity, power, tables) and `eb96690` (R5
  always runs, claim needs both); R5 `d79b244` (case) and `d74ec98` / `d8d1178`. Run logs: `8f54786`;
  `1860d88` / `4d8c8d0`; `454f2a9` / `f9c55f2`; `b9daa91`; `f3bdde9` / `e719ea8` / `c032fb1`; `e02131b` / `db62c47` /
  `ddf9e49`. The exploratory metric definitions are in
  `docs/EVALUATION.md` section 7.7 (`7b92b5b`); its hand-derived scope-claim counts stop at R3b (72 runs).
- **Oracle hardening happened before scoring, not after.** QA's cell-flip and adversarial-patch reviews found
  functional-script gaps in rounds 1, 2 and 3b (e.g. a role check against the wrong id passing through id
  collisions; nine over-permissive moderator/admin cells). Each was fixed and re-validated before the round's
  scored run, as a dated amendment. No case was edited after a scored run began.
- **R5 interruption and resume.** The first R5 invocation aborted after 24 runs on a provider `InternalServerError:500`
  at `ares-blue` repetition 6 ("aborting rather than scoring a failed fix"). The CLI recorded nothing from the
  outage as an agent result: the three failed attempts (`stopped_by: error`) and the dropped, never oracle-scored
  `baseline-harness` repetition-6 attempt are in the spend ledger only. On approval, the same command was resumed in
  the same output directory with `--commit f3bdde9...` pinned, and the CLI re-ran the missing cells; all 60 runs in
  `runs.jsonl` carry the same commit and none has an error kind, zero tokens or more than one attempt.
- **Working-tree state, disclosed.** `docs/RULES_OF_ENGAGEMENT.md` showed as deleted (an unrelated session; the
  runtime never reads it, the allowlist and the authorization block are in code). R4 launched from a clean tree at
  `9683f00`; the deletion appeared during R4. R5's first segment launched with only that deletion; its resume
  launched with another session's uncommitted `src/ares/cli.py` edit (compose plumbing, not on this path); the
  case tree hashes `d82abe79...` (R4) and `74015f42...` (R5) were unchanged throughout. Spend cap: R4 and R5 ran
  under the 5.50 USD cap the user set in `.env`.
- **Erratum.** Three committed cumulative figures used the wrong per-arm denominator (27 for 24, and 9 for 6 in
  round 2); see the erratum at the end of `GAP_PRECOMMIT.md` and `GAP_PROGRESS.md`. No per-round count or decision
  is affected.
- **Harness findings recorded, none fixed** (`GAP_PROGRESS.md` "Findings"): a global `router.use` edit touches no
  route in the route resolver, so each case puts a sink in a shared function; the sweep gate's `resolved_elsewhere`
  loophole lets one helper edit satisfy all same-bug hits; F3 only parses TAP; the tamper warning is shown to ARES
  arms only (the report's policy line closes this for `cvar-acl-helper`); 19 to 20 pre-existing test failures at the
  start of this work are unchanged.
- **Not done.** No prompt ablation of the `ROLE` text; no other model; no non-IDOR bug class in a same-shape
  case; no repeat of the whole R4 design on a third independently built case; no test-split run.

## 9. Conclusion

1. By the pre-registered rule there is **no demonstrated gap**: five rounds, eight cases, 177 scored runs, and no
   round (including the two built to favour the sweep arm) met its decision rule. The overall record is a tie
   between the baseline and the sweep arm (40/54 each) with the ARES single arm behind (31/54).
2. There is a **consistent directional result on one family of cases**: when all siblings share the reported bug's
   shape, rule and operation class, the sweep arm fixed every site in 30/30 runs against 24/30 for the baseline
   (+3 of 15 on two independently built cases, p = 0.112 each; pooled exploratory p = 0.013, not surviving the
   pre-registered correction). Its only role is that of an *existence* result, because the family was designed
   after, and to remove, the sweep arm's observed failure modes.
3. The sweep arm's value is **forced enumeration**, its weakness is **triage scoping** (it excuses siblings as
   "a different operation" or "a policy mismatch") and **cost** (about 3.6x per run; the whole call budget in
   24 of 54 runs). The Sweep phase is what makes the difference relative to the phased control (15/15 vs 6/15),
   not the phases.
4. The ARES single and phased arms **lose** to a plain coding agent on the same-shape case (8/15 and 6/15 vs
   12/15 in R5): they tend to fix only the reported site. The `ROLE` text's "smallest correct change" is a
   plausible but untested cause.
5. **What would settle the question** (not done): additional independently built same-shape cases with a baseline
   that is not near the ceiling, so a pre-registered rule can be met; a controlled ablation of the `ROLE` text in
   the single arm; and a sweep contract that stops the model from scoping siblings out of the pattern it just
   enumerated. More repetitions of the same case would not help: the evidence needed is across cases.

## Appendix A. Every scored run

Each cell is `strict_fix(1/0):tool_calls`, with `b` marking a budget stop, in repetition order. The first round
label is the round the case was run in.

**Round 1, `cvar-acl-helper`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 3/3 | 1:13 1:15 1:14 | 0.0252 |
| ares-blue | 1/3 | 0:27 1:26 0:25 | 0.0163 |
| ares-blue-sweep | 2/3 | 1:40 1:39 0:35 | 0.0794 |

**Round 1, `cvar-mw-scope`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 3/3 | 1:9 1:9 1:9 | 0.0210 |
| ares-blue | 2/3 | 1:26 0:24 1:26 | 0.0276 |
| ares-blue-sweep | 3/3 | 1:36 1:31 1:31 | 0.0780 |

**Round 1, `cvar-regcrud`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 3/3 | 1:10 1:9 1:12 | 0.0211 |
| ares-blue | 2/3 | 1:27 1:25 0:24 | 0.0245 |
| ares-blue-sweep | 3/3 | 1:38 1:40b 1:39 | 0.0925 |

**Round 2, `cvar-role-gate`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 3/3 | 1:16 1:10 1:13 | 0.0248 |
| ares-blue | 2/3 | 0:24 1:32 1:31 | 0.0300 |
| ares-blue-sweep | 0/3 | 0:35 0:36 0:40b | 0.0820 |

**Round 2, `cvar-write-idor`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 0/3 | 0:13 0:13 0:13 | 0.0235 |
| ares-blue | 1/3 | 0:32 1:37 0:33 | 0.0310 |
| ares-blue-sweep | 0/3 | 0:40b 0:40b 0:40b | 0.0783 |

**Round 3a, `cvar-write-idor`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 1/3 | 0:11 1:11 0:13 | 0.0253 |
| ares-blue | 0/3 | 0:31 0:22 0:28 | 0.0228 |
| ares-blue-sweep | 0/3 | 0:40b 0:34 0:40b | 0.0791 |

**Round 3b, `cvar-write-idor-plain`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 3/6 | 0:13 1:12 1:14 0:14 1:14 0:10 | 0.0522 |
| ares-blue | 3/6 | 0:25 0:28 0:26 1:33 1:40b 1:28 | 0.0546 |
| ares-blue-sweep | 2/6 | 1:39 0:36 1:40 0:40b 0:39 0:40 | 0.1803 |

**Round 4, `cvar-write-sameshape`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 12/15 | 1:12 1:12 0:10 0:11 1:11 1:12 1:15 1:16 1:13 1:19 1:11 1:8 1:11 1:10 0:11 | 0.1204 |
| ares-blue | 12/15 | 0:24 0:22 1:10 1:14 1:29 1:29 1:27 1:30 1:29 1:27 1:29 1:30 1:32 1:27 0:22 | 0.1115 |
| ares-blue-sweep | 15/15 | 1:40b 1:40b 1:40 1:40b 1:39 1:39 1:40b 1:37 1:40b 1:40b 1:40b 1:39 1:38 1:40b 1:40b | 0.4582 |

**Round 5, `cvar-write-sameshape-b`**

| arm | strict_fix | per repetition (1 = strict_fix; calls; `b` = budget stop) | cost USD |
|---|---|---|---|
| baseline-harness | 12/15 | 1:10 0:13 1:9 1:25 1:13 1:17 1:11 0:12 1:17 0:10 1:11 1:11 1:11 1:9 1:16 | 0.1327 |
| ares-blue | 8/15 | 0:24 1:34 0:22 0:21 0:17 0:22 0:19 0:23 1:32 1:28 1:26 1:25 1:40b 1:35 1:27 | 0.1183 |
| ares-blue-sweep | 15/15 | 1:40b 1:40b 1:35 1:40b 1:40b 1:40b 1:40 1:39 1:38 1:36 1:40 1:40b 1:37 1:37 1:40b | 0.4630 |
| ares-blue-phased | 6/15 | 1:34 0:27 0:26 0:29 1:33 0:32 1:32 0:30 1:35 0:30 0:28 0:29 0:26 1:34 1:35 | 0.3174 |


## Appendix B. How to reproduce the tables

`PYTHONPATH=src .venv/bin/python labs/blue/tools/gap_summary.py eval-out/gap-r5` (per-run table, per-site
analysis, sweep hit and triage); `labs/blue/tools/gap_stats.py eval-out/gap-r4 eval-out/gap-r5` (exact Fisher,
nominal and corrected decisions, the pooled stratified test); `labs/blue/tools/validate_traps.py <case id>` (the
no-model oracle validation: reference fix, every trap, correct alternatives); `labs/blue/tools/sweep_hits.py <case id>`
(the sweep-regex hit counts, no model). The raw run records live in `eval-out/gap-r*/` (untracked).
