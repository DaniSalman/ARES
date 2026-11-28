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

## Phase 2: not started (waiting for the orchestrator's go-ahead)
