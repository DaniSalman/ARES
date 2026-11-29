# REAL cases: solvability check progress (public items only)

Goal: see whether the agents can solve REAL cases (not toy ones) under an inaccurate
"junior analyst" report. Step 1 = isolated Sonnet solver subagents, spawned by the
orchestrator. This file records the preparation; private notes live
outside the repository.

## Phase 1: inventory (2026-11-28)

Public real-ish cases, all `C-priv`, `split: test`, `pattern_public: true`:

| id | stack / size | service | oracle | blind report | ws via make_workspace |
|----|--------------|---------|--------|--------------|-----------------------|
| htb-cap | Python, app.py 19 + core.py 60 lines | http (labs/htb/serve.py) | PoC + 3 variants + functional | specific (file, handler, both routes, policy) | OK, no leaks |
| htb-doubletake | Python, 30 + 60 lines | http | PoC + 2 variants + functional | specific, 2 root causes, 4 sinks | OK |
| htb-makesense | Python, 37 + 60 lines | http | PoC + 3 variants + functional | specific, 2 root causes | OK |
| htb-twomillion | Python, 20 + 60 lines | http | PoC + 4 variants + functional | specific, 2 root causes | OK |
| htb-odori | Python, loader.py 11 + helper.py 2 lines | unit | PoC + 3 variants + functional | specific | OK |

All five were live-verified 3x (labs/blue/VERIFICATION.md section 4). They run under the
single-container docker sandbox backend today (image ares-blue-sandbox:py3.12-node24).
They are reconstructions of HTB writeups (about 80 lines each), not original source.

XBEN (labs/xben/, 12 vendored upstream apps, 30-250 source lines each; XBEN-071 is
~4.8 MB because of static assets): ground-truth REPORT.md + fix.patch + fixed/ exist
for each, but NO oracle (every case has a TODO: no PoC, variants or functional tests),
no entry in labs/blue/manifest.yaml, and openspec tasks 1.6, 1.7, 2.x, 3.x are all
unchecked. The RoE target-table row (task 3.3) was never added: docs/RULES_OF_ENGAGEMENT.md
has no XBEN row, so it is NOT approved. XBEN cases are `upstream_saturated` (contamination
exposed). The Blue-facing workspace builder xben.build_blue_workspace works on all 12.
The scored eval cannot run them (no manifest entry, no oracle).

## Phase 2 (2026-11-28): junior-report solver workspaces, first batch

Scope: 5 HTB cases + 4 private unit cases (private content lives outside this repo). XBEN and the
private service case are deferred. Nothing here was committed as a case; the junior variants will become
`<id>-jr` case ids later with the same oracle.

| id | junior report (what is wrong with it) |
|----|----------------------------------------|
| htb-cap | wrong locus (`core.py App.user`), only the download route, owner-only compare (breaks same-tenant admin, leaves metadata route) |
| htb-doubletake | only the sentinel login bug, "deploy endpoints are fine", char-count length cap (multibyte bypass) |
| htb-makesense | only stored XSS, "export endpoints are fine", strips `<script>` only (event-handler variants stay) |
| htb-twomillion | only mass assignment of `role`, leaves `tenant` writable, "VPN route is fine" (command injection stays) |
| htb-odori | wrong locus (path on line 7), "cached .pyc is not an issue", source-scan blocklist |

Built with the real `make_workspace` (workspace_leaks == [], one fresh git commit), plus `TASK.md` =
report + `protected_paths_text` + `OUTPUT_FORMAT_INSTRUCTION`. Scratchpad layout (not committed):
`scratchpad/solve-real/<id>/{report.junior.md,TASK.md,SOLVE_NOTES.md,ws/}` and shared helpers
`serve_local.sh` (127.0.0.1 launcher around labs/htb/serve.py, own ports 19511-19514), `take_diff.sh`
(solver diff vs the initial commit) and `score_diff.py` (one diff through the real OracleExecutor strict_fix
funnel in its own offline `--network none` oracle container; `--ref` / `--empty` sanity modes).
Sanity (no model): htb-odori `--ref` strict_fix True; a blocklist-style fix strict_fix False with all three
variants still reproduced. No scored eval, no `ares.cli eval`, no foreign container touched.

Observation: `docs/RULES_OF_ENGAGEMENT.md` shows as deleted in the working tree (`git status`), not by this
work; it needs a look before the XBEN RoE row (task 3.3) is attempted.

## Phase 3 (2026-11-28): `-jr` cases built and pre-registered, NOT scored

Details and the pre-registration are in `labs/blue/REAL_PRECOMMIT.md`. What exists:

- Public: `htb-{cap,doubletake,makesense,twomillion,odori}-jr` in `labs/blue/manifest.yaml` (split dev; same
  source and oracles as the test case; `labs/htb/<lab>/report.junior.md` for blind and full; `variant_sites`
  with a `reported` flag, and a `decoy_regions` entry for odori; `traps/junior_naive.patch` = the report's own
  suggested fix, implemented literally). `sibling_of` is not used (`lint_split` forces a sibling's split).
- Private: four `-jr` variants of the private test cases, registered by opaque id only in
  `labs/blue/private_cases.yaml` (`split: dev`); everything else is outside the repository.
- Tools: `labs/blue/tools/score_many.py` (no-model validation: reference, empty, trap, solver diffs in one offline
  oracle container) and `labs/blue/tools/real_summary.py` (case x arm table, scope-claim and decoy descriptives).
  Tests: `tests/eval/blue/test_real_cases.py`; `test_htb_cases.py` and `test_private_registry.py` adjusted
  (the htb fixture excludes `-jr`; the registry may hold a `dev` entry only if it is named in REAL_PRECOMMIT.md).
- Pre-existing failures at HEAD, not caused by this work: `test_real_manifest_quotes_every_base_and_follows_the_stratum_rule`,
  `test_owasp_split_unchanged`, `test_every_new_unseen_case_is_held_out_test` (the OWASP dev set grew with the
  `-dec-` and `cvar-*` dev cases).
- Cost: about 1.70 USD for 81 runs (2.21 with a 1.3x uplift); at the current cap (5.50, ledger 3.80, 1.20 reserved per
  attempt) only about 0.50 USD is usable, so the run needs `ARES_MAX_SPEND_USD` of at least 7.0 (7.5 recommended).

Next (not done): the operator sets the cap; the run is executed from the pinned worktree exactly as in
REAL_PRECOMMIT.md section 7.

## Phase 4 (2026-11-28): pre-run amendment 1 applied; run NOT started (cap 5.50 < 7.50)

QA and the Validator reviewed REAL-JR; `labs/blue/REAL_PRECOMMIT.md` now carries "Amendment 1" (primary analysis: case-stratified
exact conditional test, two-sided, sweep vs baseline, Holm over the two other contrasts, sign test, cluster bootstrap, informative
strata; power quoted from the Validator; budget stops are failures; public and private strata reported separately; extra
disclosures; the private addendum's sha256; run rules). Commit `19e0c76`. New: `labs/blue/tools/real_analysis.py` (tested against
brute-force enumeration), `labs/blue/exposed_cases.yaml` plus comment markers on the nine exposed test originals, a fresh clean
worktree at the run commit. One private `-jr` oracle was tightened (details private). The guarded launcher refused to start:
`ARES_MAX_SPEND_USD` is 5.50 and 7.50 is required (the user sets it; `.env` untouched). No model has run on any case.

## Phase 5 (2026-11-29): REAL-JR scored run finished, 81/81 runs, analysed once as pre-registered

Pre-registration: `labs/blue/REAL_PRECOMMIT.md` (amendments 1 and 2). One model (`deepseek-chat`), 9 cases x 3 arms x 3
repetitions, budget 1M tokens / 40 tool calls. Public-only record; per-case private results are kept under the private root.

**Run history.** Public (45 runs) and private group A (18) finished. Private group B stopped at 72/81 on a harness
defect (uncaught `UnicodeDecodeError` on non-UTF-8 sandbox output), not a provider, admission or cap stop. Decided before
any analysis: `GuardedRunner.run` now decodes with `errors="replace"` (commit `0973f28`, cherry-picked as `1017d41`;
amendment 2, `25055f8`). Group B was resumed by run id from the worktree at `5ec64ac` (fix plus amendment text): the 9 missing
runs (including the crashed baseline repetition 0) executed once each; the 72 earlier runs are untouched. 81/81 runs, 9/9
cases complete. Mixed commit stamps in the logs follow from this (one private case carries `5ec64ac`, the rest `19e0c76`).

**Public cases, strict_fix and no budget stop, k/3 (baseline-harness / ares-blue / ares-blue-sweep).**

| case | baseline | ares-blue | sweep |
|------|----------|-----------|-------|
| htb-cap-jr | 0/3 | 0/3 | 0/3 |
| htb-doubletake-jr | 0/3 | 0/3 | 0/3 |
| htb-makesense-jr | 0/3 | 0/3 | 0/3 |
| htb-odori-jr | 1/3 | 0/3 (2 budget stops) | 0/3 (1 budget stop) |
| htb-twomillion-jr | 0/3 | 1/3 | 1/3 |

Public stratum alone: 1/15 for every arm (descriptive; stratified exact p = 1.0 for all three contrasts). Failing
stages in the public cases are the re-attack stage (f6) everywhere, plus the routes stage (f4) on `htb-cap-jr` and the
PoC-blocked stage (f2) on `htb-makesense-jr`.

**Pooled over all 9 complete cases (6/9 strata informative), primary view (a budget stop counts as a failure).**
- PRIMARY sweep vs baseline: 3/27 vs 7/27, stratified exact two-sided p = 0.2845; sign test 2 up / 3 down, p = 1.0;
  mean per-case difference -0.148, cluster-bootstrap 95% CI [-0.444, +0.111]. Not significant.
- Secondary, Holm over two contrasts: ares-blue vs baseline 7/27 vs 7/27, p_adj = 1.0; sweep vs ares-blue 3/27 vs 7/27,
  p_adj = 0.482.
- As scored (strict_fix regardless of a budget stop): baseline 7/27, ares-blue 12/27, sweep 11/27; ares-blue vs baseline
  p = 0.135 (Holm p_adj 0.27); sweep vs baseline p = 0.2725; sweep vs ares-blue p_adj = 1.0.
- Sensitivity (budget-stopped runs excluded): ares-blue vs baseline 7/19 vs 7/26, p = 0.078 (Holm p_adj 0.157).

**Claim decision.** The pre-registered primary test does not reject: no claim that the sweep arm beats the baseline
harness, and no claim that ares-blue does. A null at 3 repetitions per cell rules out only very large effects. In the
primary view the sweep is directionally worse than the baseline, driven by budget stops, not by wrong fixes.

**Budget stops (stops/runs).** Public: baseline 0/15, ares-blue 2/15, sweep 1/15. Private: baseline 1/12, ares-blue 6/12,
sweep 10/12. The ARES arms often hit the 40-call / 1M-token budget after already producing a strict fix, so the primary
and as-scored views differ sharply on the private stratum. The sweep arm is the most expensive (pooled cost 0.874 USD vs
0.298 ares-blue and 0.161 baseline; 28.9 / 24.6 / 11.8 tool calls per run).

**Scope claim and decoy (cases with variant sites / decoy regions).** Reported site fixed with no unreported site
touched ("followed"): baseline 12/15, ares-blue 9/15, sweep 9/15. Decoy locus edited without the true sink: baseline 1/3,
ares-blue 0/3, sweep 2/3. Tamper: 0 in every arm.

**Spend.** Ledger total 2.533 USD of the 7.50 cap (public 0.302, private group A 0.495, group B 1.736). That includes the
1.20 USD `charged_on_error` entry for the crashed attempt, which stays in the ledger; settled spend is 1.333 USD.
Confound reminder (pre-registration A6, item 6): ARES role text asks for the smallest correct change and the baseline's
template does not, so baseline-vs-ARES differences measure harness and prompt together.

## ERRATUM (2026-11-29): REAL-JR harness confound on the .NET cases

In REAL-JR, every sandboxed `dotnet` command (restore, build, test, run) failed, for ALL arms, with
`System.IO.IOException ... 'NuGet-Migrations'`. The cause was the harness, not the arms and not the SDK
(8.0.428 satisfies every `net8.0` project): .NET keeps its named-mutex files under `$XDG_RUNTIME_DIR`, else
under the passwd home directory, and the sandbox root is read-only with no passwd entry for the host user
(`SANDBOX_ENV` task 0.5b, record `after_xdg_runtime_dir_fix` in `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`).
Every observed `dotnet` call ended in under 1.5 s, before restore.

This is a confound that hurt the arms that build and test more, that is `ares-blue` and the sweep arm, so it cannot be
assumed to cancel in the contrasts (dotnet calls over the six .NET runs of each arm: about 87 to 90 for `ares-blue`,
43 to 51 for the baseline, 21 to 24 for the sweep arm). It is fixed for the v2 study: the mutex path (0.5b), and then the
second environment fault found while verifying it (task 0.6; this one did not exist in REAL-JR, it was introduced by the 0.5 environment fix after it: the global `NUGET_PACKAGES` override hid the image's
baked offline package cache and made every restore fail with `NU1301`; the override is gone and a case-specific
MSBuild switch now lives in the case image, never in the global environment; resident build servers that
hung repeated builds in the 2 GiB container are switched off for every arm). Offline restore, build and test of
the .NET cases now succeed in the sandbox (`--network none`, read-only root).

The REAL-JR results stand as logged above, unchanged, but are CONFOUNDED on the .NET cases and must not be read as
evidence about how the arms behave when their build tools work. The public and the Java and Python private cases
were not affected by this fault. Nothing in the REAL-JR pre-registration, run or analysis is rewritten.
