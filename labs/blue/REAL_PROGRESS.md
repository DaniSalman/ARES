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
