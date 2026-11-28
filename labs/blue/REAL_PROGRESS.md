# REAL cases: solvability check progress (public items only)

Goal: see whether the agents can solve REAL cases (not toy ones) under an inaccurate
"junior analyst" report. Step 1 = isolated Sonnet solver subagents, spawned by the
orchestrator. This file records the preparation; private (oa / ClassMate) notes live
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
ClassMate service case are deferred. Nothing here was committed as a case; the junior variants will become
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
