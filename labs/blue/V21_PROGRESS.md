# Blue v2.1 progress (coder note)

Resume note for the coder (updated as work lands). Scope: Blue v2.1, the general fixes of the
round-3 diagnosis (`labs/blue/V2_DEV_LOG.md`, "Round 3 diagnosis"), as NEW arms so the round-3 v2
arms stay reproducible. Code and unit tests only: no eval run, no model call, no spend. Held-out
cases are never read; no dev-case id, route, file name or payload is in code, prompts or tests.

## Arm names (CLI)

- `ares-blue-v21` (non-phased) and `ares-blue-v21-sweep`, configs in `configs/blue/v21/`
  (`--blue-config configs/blue/v21/`; the study budget as for v2: `--budget configs/blue/v2-study/budget.yaml`).
- Built from `V21Config` (`V2Config` + `dispatch_routes: true`). Registry: `V21_ARMS` in
  `src/ares/eval/blue/arms/__init__.py` (`V2_ARMS` and the v2 configs are unchanged).

## Done

- F2 route extraction for hand-rolled dispatch: `src/ares/blue/tools/code_graph/dispatch.py` (one engine
  over `Func.body` for ast, tree-sitter and the regex fallback), `DispatchRoute` in `facts.py`, routes in
  `conventions.py` (`Builder._dispatch_routes`), switch `CodeGraph(dispatch=...)` (default off).
  Tests: `tests/blue/tools/test_code_graph_dispatch.py`, fixtures `tests/blue/dispatch_fixtures.py`.
- F1a sink inventory: `code_graph/sinks.py`, `graph_query kind=sinks` (v2.1 tool only). Tests:
  `test_code_graph_sinks.py`, `test_graph_query_v21.py`.
- F2 siblings fallback (a result with what the graph has and, for a function, functions sharing sensitive
  callees, instead of an error) and the authn-only note of `unguarded_routes`: `graph_query_tool(v21=True)`.
- F1/F3/F1c prompts: `ROLE_V21` in `prompts.py`; `system_prompt_v2(..., role=)`.
- Arms: `arms/v21.py`, `arms/v21_sweep.py` (inventory in `finish_analysis`, `other-defect` verdict enforced
  like `same-bug` in Patch, `not_fixed` with a technical reason, scope-only `safe`/`unsure` refused).
  Hooks added to `v2.py` and `v2_sweep.py` (class attributes, `_triage_problems`, `_auto_candidates`,
  `_waivers`, `new_diag`), round-3 text pinned by hash in `tests/blue/arms/test_arm_v21.py`.
- Diagnostics: `V2Diagnostics.v21` (note block only for v2.1 arms), `sinks` query kind counted.

## Offline proof (new hard requirement): DONE

Report `$PRIV/v2-dev/v21_proof.md` (private); sanitized table in `V2_DEV_LOG.md`, "v2.1 changes". Harness (private, not tracked):
`$PRIV/v2-dev/v21_proof/` (`proof_core.py`, `run_proof1.py`, `run_proof3.py`, `run_extra.py`, `make_report.py`). Pass 1 = a363bb7 (before
measuring), pass 2 = 580f5dc (general changes found by measuring; not independent on the dev repos). Verdict: F2 fixes a real tool defect
and the inventory lists the missed different-class sites; no evidence on behaviour; open issue: 20 s graph cap gives a partial graph without the
reported file on the two large .NET repos (predates v2.1).

## Next / not done

- Nothing in `labs/blue/tools/*` (gate, freeze, preflight, analysis) knows the v21 arm names: they are keyed to
  the v2 names; a v2.1 round needs them extended (another session owns grader/rescore code, not touched).
- No OpenSpec delta written for v2.1 (the dev log section is the record).

## Blockers / notes

- Pre-existing failures at the base commit, unrelated: `tests/eval/blue/test_corpus.py`,
  `tests/eval/blue/test_htb_cases.py::test_owasp_split_unchanged`, `tests/eval/blue/test_cases.py::
  test_real_manifest_quotes_every_base_and_follows_the_stratum_rule` (owasp corpus data).
- The regex fallback (`extract_lexical`) mistakes some call statements inside C#/Java bodies for method
  declarations (pre-existing); routes are still found, some calls inside a branch are missed.
- Run `tests/blue` with plain `-q` (the repo's addopts already has `-q`; `-qq` hides the summary).

## Key paths

`src/ares/blue/tools/code_graph/{dispatch,sinks,queries,conventions,build}.py`, `src/ares/blue/tools/graph_query.py`,
`src/ares/blue/arms/{v21,v21_sweep,v2,v2_sweep,v2_common,v2_build}.py`, `src/ares/blue/{config,prompts}.py`,
`src/ares/eval/blue/arms/__init__.py`, `configs/blue/v21/`, `tests/blue/{dispatch_fixtures.py,arms/test_arm_v21.py,tools/test_*dispatch*,test_*sinks*,test_graph_query_v21.py}`.

## 2026-11-30 priority change: v2.1 PARKED (not in the confirmatory study)

The gate held for the v2 (505a63d) arms and they are frozen; v2.1 is out of the study. The coder's order
became: (1) `--jobs`, (2) the v2 path stays byte-identical, (3) park the rest.

Done: `ares eval blue --jobs N` (commit 1800499): N process shards over one shared spend ledger, see
`src/ares/eval/blue/shards.py` and `tests/eval/blue/test_{jobs_shards,spend_concurrency}.py`. Safe N = 2
(2 to 4 accepted; not for compose cases; keep the .NET groups at 1 or 2). A zero-spend Docker smoke
(`--jobs 2`, stub arm, two public dev cases, two repetitions) ran clean: two shard processes, own oracle
containers (none left), 4 runs merged, one ledger with both pids.

Parked (uncommitted, not in the tree; a patch of the working-tree edits and the new cache module are
kept under `$PRIV/v2-dev/v21_wip/`): the F1 flag split (`remit`; arms `ares-blue-v21x`,
`ares-blue-v21x-sweep`), the role built from segments (`role_v21(remit=, least_privilege=)` and the
two-sided access rule), `graph_query_tool(sinks=)`, the graph pre-build cache keyed by the snapshot's
content hash (`code_graph/cache.py`, `graph_prebuild`, `V2Arm.prepare`). NOT started: H1 to H5 hardening
(inventory entries omitted from the triage, scope-free `safe`/`unsure`, `inventory_note`, the +-5 window
for other-defect, the `not_fixed` reason), enforcement parity for the non-phased arm, the labs/blue/tools
arm names, the QA findings in `$PRIV/v2-dev/v21_qa.md`.
