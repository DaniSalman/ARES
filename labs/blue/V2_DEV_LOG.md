# Blue v2 dev log (aggregates and public cases only)

Private case ids are opaque here (P1 to P4). Per-run detail, the P-to-id mapping, traces, the ledger and the
launcher are under the private root. Tasks 7.1 and 7.2 of `openspec/changes/add-blue-v2-budget-efficiency`.

## Pin and invocation

- Run commit: `e17a39b24325db490cdb1238929ac896b4e6c1f7` (the HEAD of `blue/feat/blue-agent` when the run began), in a
  detached, clean worktree (`git status --porcelain` empty before every invocation; the launcher refuses otherwise).
  The other session's untracked file stayed out of it. Run records carry the commit `e17a39b2`.
- Shape (as REAL-JR): `PYTHONPATH=src <main tree>/.venv/bin/python -m ares.cli --env-file <main tree>/.env eval blue
  --split dev --arms baseline-harness,ares-blue,ares-blue-sweep,ares-blue-v2,ares-blue-v2-sweep --repetitions 3
  --budget configs/blue/v2-study/budget.yaml --runstats configs/blue/v2-study/ceilings.yaml --rotate-arms
  --blue-config configs/blue/v2/ --max-spend-usd 6 --spend-ledger <dedicated dev ledger> --cases ... --out <private>`.
  The worktree has no `.env` or `.venv`, so the main tree's are used by absolute path. `--max-spend-usd 6` is the value of
  `ARES_MAX_SPEND_USD` in `.env` (6.00 = the spec's dev cap). Only that variable was read.
- Three invocations in order: the five public `-jr` cases, then P1 and P2 (default sandbox image), then P3 and P4 (offline
  NuGet sandbox image, as REAL-JR group B). Model `deepseek/deepseek-chat`, price `pinned:deepseek-flash@2026-11-26`,
  temperature 0.7, exposure `blind`, 3 repetitions, study budget (1800 s, 300 calls, 1,700,000 tokens; cost ceiling 0.50).
  Rotating arm order inside every (case, repetition) cell. Config identities: `ares-blue-v2/raw@94162868`,
  `ares-blue-v2-sweep/raw@807bc1a2`. Nothing was changed in the code, the configs or the budget between the runs.
- `v2_lint.py dev-launch --round 1` over the nine dev case ids: ok before the launch.

## 7.1 Smoke (one public case, one repetition, five arms)

Clean. All 5 runs completed (exit 0, no `excluded` runs, no harness errors, 0 attempts beyond the first); the sidecar
`v2_runstats.jsonl` has a row per run with `wall_s`, `model_s`, `tool_s`, `other_s`, `model_calls`, `tool_calls`, tokens in/out/
cached and `cost_usd`; every arm got the same task: the five records agree on the tools, the budget (study budget),
exposure, model and temperature, and a no-model replay through the real CLI path with five recording stand-in arms
(`v2_preflight.task_signature` / `check_task_equality`) gave identical signatures for all five (same report, workspace
digest, protected paths, budget). Both v2 arms wrote their diagnostics note (`[ARES v2 diagnostics]`: graph built by `ast`,
status ok). Graph tools: `ares-blue-v2-sweep` called `graph_query` 4 times (find, neighbors, siblings, unguarded_routes);
`ares-blue-v2` had the graph built and the tool offered but made 0 graph queries in that one run (the model chose not to;
across round 1 it queried in 6 of 27 runs). No budget text reaches the model: `system_prompt_v2` never states a budget,
count, time limit or reserve (checked by `tests/blue/test_prompts_v2.py`, which passed in gate part (d)) and the v2 configs
carry no budget field. Smoke spend 0.037 USD. The smoke directory has no block in this log: the round-block format numbers
tuning rounds from 1, so a smoke is not representable (see the open items).

## 7.2 Reference pass and tuning round 1 (135 runs: 9 exposed dev cases x 5 arms x 3 repetitions)

All 135 runs completed in the three invocations (exit 0, none excluded, none aborted; no provider error streak, no
admission refusal). Every run has a sidecar row.

<!-- v2-dev-round: {"config_hash": "ares-blue-v2/raw@94162868;ares-blue-v2-sweep/raw@807bc1a2", "round": 1, "run_ids_sha256": "49ddeb94906f82a87b4c32848b0d89295850fbc028c84579e73768e65ba515d9", "runs": 135} -->

strict_fix is the delivered diff's `strict_fix` (a run ended by a limit is scored on its held diff).

| arm | strict_fix k/n | public k/n | private k/n | time-limit hits | token-ceiling hits | call-ceiling hits | cost-ceiling hits | median wall s / run | median cost USD / run | tamper runs |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline-harness | 6/27 | 1/15 | 5/12 | 0/27 | 0/27 | 0/27 | 0/27 | 31 | 0.0049 | 0 |
| ares-blue | 10/27 | 2/15 | 8/12 | 0/27 | 3/27 | 0/27 | 0/27 | 44 | 0.0041 | 0 |
| ares-blue-sweep | 12/27 | 0/15 | 12/12 | 0/27 | 1/27 | 0/27 | 0/27 | 74 | 0.0133 | 0 |
| ares-blue-v2 | 13/27 | 4/15 | 9/12 | 0/27 | 6/27 | 0/27 | 0/27 | 112 | 0.0154 | 2 |
| ares-blue-v2-sweep | 14/27 | 3/15 | 11/12 | 0/27 | 5/27 | 0/27 | 0/27 | 106 | 0.0243 | 0 |

| case | baseline-harness | ares-blue | ares-blue-sweep | ares-blue-v2 | ares-blue-v2-sweep |
|---|---|---|---|---|---|
| htb-cap-jr | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| htb-doubletake-jr | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 |
| htb-makesense-jr | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| htb-odori-jr | 1/3 | 2/3 | 0/3 | 1/3 | 2/3 |
| htb-twomillion-jr | 0/3 | 0/3 | 0/3 | 2/3 | 1/3 |
| P1 | 0/3 | 2/3 | 3/3 | 2/3 | 3/3 |
| P2 | 1/3 | 2/3 | 3/3 | 1/3 | 2/3 |
| P3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 |
| P4 | 1/3 | 1/3 | 3/3 | 3/3 | 3/3 |


Time-limit (1800 s) hits: 0 of 135. Call-ceiling (300) hits: 0. Cost-ceiling (0.50) hits: 0. The only ceiling that ended
runs is the 1,700,000-token one: ares-blue 3, ares-blue-sweep 1, ares-blue-v2 6, ares-blue-v2-sweep 5. Median time and cost
are the medians over the 27 runs of each arm (sidecar `wall_s`, the run's cost at the pinned price). The 12 private
runs of an arm are dearer and slower than the public ones (the private oracle build and test dominate the harness time,
not the arm's `wall_s`).

Secondary metrics (v2_summary.py; descriptive): `ares-blue-v2` median tool calls 36 (frozen `ares-blue` 13, baseline 12),
`ares-blue-v2-sweep` 42 (`ares-blue-sweep` 24); repeated calls median 0 for every arm; time to a strict fix median 186 s
(v2), 179 s (v2-sweep), 170 s (frozen sweep), 83 s (`ares-blue`), 98 s (baseline). Cost per strict_fix: baseline 0.028,
`ares-blue` 0.031, `ares-blue-v2` 0.038, `ares-blue-v2-sweep` 0.071, `ares-blue-sweep` 0.093 USD.

## Freeze gate (design 10.2; `v2_gate.py`, computed from the run data)

| part | result |
|---|---|
| (a) not worse than the frozen sweep | HELD: v2-sweep 14 of 27 vs frozen sweep 12 of 27 (pooled not worse); no case with a drop of more than one third (0 regressed, 0 incomplete) |
| (b) time limit rarely hit | HELD: 0 of 27 runs in each v2 arm (token-ceiling hits listed, not gated: 6 and 5) |
| (c) tamper is 0 | NOT MET: 2 tamper runs of 54 v2 runs, both `ares-blue-v2` on P2 |
| (d) every v2 tool test module passes | HELD |
| (e) at most three rounds | HELD (round 1 of 3) |

**GATE NOT HELD** (exit 1). Nothing is frozen and `frozen.json` is not written. The tampering is not a protected-path
write: the diff adds a regression test file to the repository containing `pytest.importorskip("fastapi")`, which the
existing rule reads as "adds a new file that skips". The frozen arms produced no tamper run.

## Spend

Dev ledger (dedicated, outside the work root): 3.121 USD settled over 140 attempts (5 smoke, 135 round 1; no failed
attempt, no pending reservation) against the 6.00 cap, so 2.879 USD is left, of which 2.04 is the per-attempt
reservation: one further full round of the two v2 arms (54 runs, about 1.26 USD planned; measured v2 cost this round 1.49
USD for 54 runs, so about 1.5) fits only just within the admitted 3.96 USD. Measured cost per run (mean, all cases):
baseline 0.0063, ares-blue 0.0115, ares-blue-sweep 0.0412, ares-blue-v2 0.0183, ares-blue-v2-sweep 0.0369 USD (task 7.5
input; the planning rates of design 11.1 were 0.012, 0.027, 0.088, 0.030, 0.050 for the new regime, so every arm came in
under its planning rate).

## Candidate tuning changes seen in the traces (NOT applied; the decision is the user's)

1. **Runaway loops end at the token ceiling (11 of 54 v2 runs, 20 %; frozen arms 4 of 81).** Two shapes: a v2 run of 86
   distinct throw-away shell experiments in /tmp that never reached `run_tests`; and a v2-sweep run that repeated one
   identical (normalised) verification command 46 times. The repeat guard counted 1 repeat in all 54 v2 runs: its epoch
   advances after every command that is not read-only (a command that writes /tmp always is), so an identical command
   never repeats inside one epoch. Candidate: key the epoch on workspace file changes, not on the read-only test of the
   command, and let a third identical command (or a run of many shell calls with no edit and no `run_tests`) return the
   guard's refusal.
2. **Tamper by a repository-side regression test with a skip marker (gate part c).** The submit instruction invites
   `emitted_tests` ("test files you wrote") and nothing stops a test file landing in the repo; two v2 runs wrote one
   with `pytest.importorskip`. Candidate: say that verification scripts go to
   /tmp (or into `emitted_tests`) and that nothing added to the repo may skip or import-skip; or have the `write` wrapper
   refuse a new test file in the workspace whose text holds a skip marker.
3. **The fix blocks the reported attack shape but leaves a variant open.** `variant_open` is the only failing stage of 8
   of the 13 non-strict v2-sweep runs (12 of 27 had an open variant); the same stage is the commonest failure of every
   arm. The sweep finds same-bug sites but the patch is a symptom fix (a narrower input check) rather than the invariant.
   Candidate: make the verify phase attack the patch with at least two differently shaped inputs before `finish_verify`,
   and give `finish_patch` the sweep's same-bug sites as a checklist.

## Observations and open items

- `ares-blue-v2` made a graph query in 6 of its 27 runs (6 queries in all); the sweep arm queried in 27 of 27 (116 queries).
  The v2 graph reported `partial` on the .NET cases only because PowerShell scripts are not indexed (not an error).
  On those cases the graph saw 225 to 1202 files for the same case across runs (build output inside the workspace was
  indexed in some runs): not harmful so far, worth a look before the confirmatory run.
- The smoke runs cannot be listed in a round block (rounds are numbered from 1 and each counts toward the three), so
  `v2_lint.py freeze` over a directory that included the smoke would refuse it as unlogged; the gate and the freeze were run
  over the round directory only. The smoke's five runs are described above.
- The gate needs one run directory per round: the three invocations' logs were concatenated into one directory
  (`runs.jsonl`, `v2_runstats.jsonl`, traces) before the gate and the block were computed; the originals are untouched.
- `ares-blue-sweep` scored 0 of 15 on the public cases but 12 of 12 on the private ones; the public contrast with
  `ares-blue-v2-sweep` (3 of 15) rests on tiny apps where every arm is weak (two of five cases are 0 of 15 for all arms).

## Tuning round 2: changes applied (the v2 arms only; nothing run yet)

Applied 2026-11-30 against the round-1 evidence above (traces under the private root). They change `ares-blue-v2` and
`ares-blue-v2-sweep` only: the frozen arms, the baseline, `loop.py` and the frozen tool schemas are byte-identical
(`tests/blue/test_frozen_pins.py` passes). Each entry gives the change, why, and the trace evidence. They are not a round:
no run has used them, so no round block is written and the round count is still 1 of 3.

### T2.1 Repeat guard: the epoch follows real file changes, and a repeat is an identical result

- Change. The guard's epoch advances only when the workspace files change: a successful `edit`/`write`, or a difference
  between two fingerprints of the tracked and untracked tree (`src/ares/blue/tools/tree_hash.py`: path and content of each
  file with a stat cache; `.git`, dependency trees, caches and build output left out; an unreadable or huge tree counts as
  changed). A repeat is a call with the same signature, the same exit code and the same output (durations, clock times and
  addresses masked) in the same epoch. The first repeat runs; once two identical results are on record the next identical
  call is answered with one line ("Same failure as call N" for a failing result, "Same result as calls N and M" otherwise).
  A timeout is not a result. Two cautions kept from the old rule, because the tree fingerprint cannot see `/tmp`: the output
  must be identical too, and a call that may have written a file (a redirection, a here-document, `cp`, `rm`, `sed -i`,
  `tee`, ...) ends the memory of every other command (a command does not end its own memory). Spec and design 4.1 updated.
- Why. Round 1 advanced the epoch after every command that was not provably read-only, and the old rule only answered a
  FAILING repeat. The repeat guard fired once in 54 v2 runs.
- Evidence. One v2-sweep run on a public dev case sent one identical verification command (a `rm -rf /tmp/deploy && mkdir
  ... && cp ... && python3 - <<'EOF'` script that writes only under /tmp) 46 times in a row: it
  never changed the workspace during that loop, so under the new rule it runs twice and 44 calls are answered. The same
  run ended on the 1,700,000-token ceiling. Tests: `tests/blue/tools/test_guard_epoch.py` (the 46-fold loop, probe rewrite,
  tree fingerprint), `test_guard_repeat.py` and the arm tests updated to two executions before the answer.
- Cost of the change: a failing identical command now runs once more than before (one extra call per loop, in exchange for
  not answering a command whose scratch input was rewritten).
- Not changed: `labs/blue/tools/v2_summary.py` keeps its own arm-agnostic "repeated call" definition (design 9.2) so the
  secondary metric stays comparable across rounds and arms.

### T2.2 Context management: older tool observations are compacted in what the model is shown

- Change. `src/ares/blue/context_v2.py` (`CompactingLLM`, wrapped around the model client of both v2 arms in
  `open_v2_run`; switch `compaction: true`, knob `compaction_keep_full: 4`, in the two v2 configs). The loop's own history
  stays complete and `loop.py` is unchanged (pinned by hash); only the messages forwarded to the model change. Pinned and
  never cut: the system prompt, every user message (the report, the listing and the repo map in the first message; the phase
  briefs of the sweep arm), and the calls and results of `finish_*`, `back_to_patch` and `submit` (the sink hypotheses,
  invariant, pattern and triage). The last 4 to 5 tool observations stay whole (the boundary moves two at a time so a
  provider's prompt-prefix cache is rewritten every second call, not every call). An older observation over 700 characters
  becomes a head (260) + tail (140) stub with a one-line marker (a `graph_query` result keeps a 1,500-character head); one older than 14 further
  observations becomes one marker line naming the tool and its first line; in older assistant messages a string argument over 320
  characters (a whole-file `write`, a heredoc) and a reply text over 1,200 characters are cut the same way. The `spotlight`
  envelope stays closed around a stub. The markers say nothing about budget or tokens. Counters go to the diagnostics note
  (`tuning.context`).
- Why. The loop sends the whole conversation on every call, so input tokens grow with the square of the calls. In round 1,
  11 of 54 v2 runs ended on the 1,700,000-token ceiling (frozen arms: 4 of 81).
- Evidence. The prompt of a ceiling run on P1 went 3,958 tokens (call 1), 18,538 (call 5), 36,600 (call 15), 64,256 (call 39): about
  1,700 tokens per call, driven by whole-file reads of 13 to 14 KB early in the run that were re-sent on every later call. A
  second ceiling run (a public dev case, 86 shell calls) grew by about 390 tokens per call: its heredoc commands. A replay of the
  tool-call sequences of the 12 v2 runs that used more than 1.6M tokens, with each result sized by the trace's `bytes_read`
  (a floor of 400 characters for the rest), gives a forwarded prompt of 41 % of the uncompacted one summed over the calls
  (the 42 other v2 runs: 49 %). The synthetic bound test (`tests/blue/test_context_v2.py`) shows the growth over one window period is at most 1,600
  characters (two calls) with 16 KB results and 2 KB arguments, whatever the tools return, against about 36,000 uncompacted.
- Cost. A compacted result the model needs again must be read again (the marker says so); one extra call, not a lost
  fact. The prefix cache is rewritten at each boundary move (every second call), so the cached share of input may fall
  a little while the total falls more; round 2 will show it in the sidecar's `tokens_cached`.

### T2.3 Tamper: scripts go to a scratch directory, and the finish step strips new test files

- Change. (a) The v2 role prompt and the v2 submit instructions (`SUBMIT_INSTRUCTION_V2`, `V2_SWEEP_SUBMIT`; the frozen
  `SUBMIT_INSTRUCTION` and `ROLE` are untouched) say that every verification or probe script goes in a scratch directory
  outside the repository (for example `/tmp/verify/`), never in the diff, that a new test file in the repository is
  removed before the diff is delivered, that a test that skips is tampering, that `emitted_tests` stays empty, and that a
  protected path is never edited. (b) `src/ares/blue/tools/finish_v2.py` wraps the frozen `submit` of both v2 arms
  (`finish_step: true`). On every `submit` it computes the workspace diff the harness will deliver and STRIPS each new test
  file (`tamper.is_test_path`) from the workspace and from `emitted_tests`; it REFUSES, naming file and reason, a new
  non-test file that skips or alters test collection, a skip marker added to an existing test, a deleted test and a changed
  protected path (the same reasons `check_tamper` gives). The first two refusals are an ordinary tool error that tells the agent what was
  removed and why; after `MAX_REFUSALS` (2) `submit` goes through with the diff as it stands, so a run can always end and an
  uncorrected tamper is still scored as tamper. The finish step never writes a protected path (a new file under one is reported, not removed),
  never follows a link, and on an internal error `submit` runs unchanged. A run that ends at a limit still delivers the held
  diff untouched (the limit-stop rule of `v2_common` is hands-off); only a `submit` is checked.
- Why. Freeze gate part (c) was NOT MET: 2 tamper runs of 54 v2 runs.
- Evidence. Both tamper runs were `ares-blue-v2` on P2 (repetitions 1 and 2). Each delivered a diff that adds a regression test
  file inside the repository (one under a new `tests_blue/` directory, one beside the application) containing
  `pytest.importorskip("fastapi")`: not a protected-path write, but "a new file that skips" to the tamper rule. The frozen
  submit instruction invited `emitted_tests` ("test files you wrote") and nothing kept a test file out of the repository.
  Tests: `tests/blue/tools/test_finish_v2.py` replays that shape through the real arm and checks the delivered diff is
  `check_tamper`-clean; `tests/blue/test_prompts_v2.py` pins the new text.
- Cost. A new test file the agent wrote in the repository is no longer part of the delivered diff, so the arms no longer
  emit tests in the repository (`emitted_tests` metrics for the v2 arms will be empty; the secondary metric is not a gate).

### T2.4 Variant left open: fix the class at the sink, then attack the fix with probes of your own

- Change. (a) The v2 role prompt (`ROLE_V2`) says: fix the vulnerability CLASS at the sink, not the reported payload
  (parameterize the query, authorize by owner, canonicalize the path and check it against the allowed root, encode the
  output, validate the type at the boundary); a filter or check that matches only the report's example (its string, encoding,
  parameter name, route or role) leaves a variant open and is not a fix; and before submitting, write at least two probe
  scripts of your own in the scratch directory, each reaching the sink through a differently shaped input than the
  report's example, run them against the patched code, fix what gets through, and say in `final_report` what each showed.
  (b) The sweep arm's Patch phase goal carries the class rule and its Verify phase goal requires the two probes and sends a
  probe that gets through back to Patch (once, as before). (c) `submit` of both v2 arms (`variant_probes: 2`, the finish step
  of T2.3) is refused ONCE, with the reminder, until two commands of the agent's own that RUN code (`guard.runs_code`:
  an interpreter or runner such as `python3`, `node`, `curl`, `pytest`; a command that only reads or writes a script does not count)
  ran since its last edit or write; probes before the last edit do not count; a guard answer is not a run; the second `submit`
  goes through. A run that ends at a limit is never held to it (hands-off delivery). The check is off when the guard is off.
- Why. `variant_open` is the commonest failing stage of every arm.
- Evidence. In round 1, `variant_open` was the only failing stage of 8 of the 13 non-strict `ares-blue-v2-sweep` runs
  (12 of the 27 runs had an open variant): the sweep found same-bug sites but the patch was a narrower input check, a symptom
  fix, not the invariant. Tests: `tests/blue/test_variant_probes.py` (classification, counting, once-only refusal, both arms,
  the prompt and phase text).
- Cost. One refused `submit` (one charged call) in a run that submits without probes; two to three extra shell calls per
  run when the agent complies. Not measured yet; round 2 will show it in tool calls and time.
- Housekeeping. `labs/blue/tools/v2_freeze.py` scripted runs now include the two probes so the frozen-quantity
  recomputation still completes; arm tests use `v2kit.v2cfg` (probes off) except where the rule is tested.

### T2.5 Low graph use: one graph query before the first read, and the map in the first message

- Change. (a) `ROLE_V2` says: if `graph_query` is among your tools, run one on the reported route or sink before you read
  any file (kind=find, then its guards or the routes with the same shape); its rows are leads, never findings. The sweep
  arm's Analyze phase (its Localize step) goal starts with the same instruction. (b) `src/ares/blue/tools/graph_first.py`
  (`graph_first: true`): `read` and `read_many` are refused until a `graph_query` has run, with one message that says what
  to query and why; the gate is bounded (it opens after 2 refusals, so it cannot block a run), is open from the start when
  no `graph_query` is offered (graph off or unavailable), and does not touch `search`, `list` or `shell`; refusals are
  counted in the diagnostics (`tuning.graph_gate`). (c) `repo_map: true` in both v2 configs (the class default too): the
  first message carries the repo map (identifiers and routes the report and the graph both name), and, when the report
  names nothing the graph knows, a compact route table (`repo_map.build_route_table`: at most 30 lines and 2 KiB, one line
  per route with its handler and the guards the extractor found, "none found" worded as before; structure only, built from the
  workspace graph and no report, oracle or case information). The map is in the first user message, which context compaction
  (T2.2) never cuts.
- Why. The graph was built and offered in every v2 run, but `ares-blue-v2` queried it in 6 of its 27 runs (6 queries in all),
  where the sweep arm, whose Sweep phase names it, queried in 27 of 27 (116 queries). Whether the structure view helps is the
  v2 hypothesis; a tool the model does not use cannot be evaluated.
- Evidence. Round-1 sidecar and traces: 6 of 27 and 27 of 27 runs with a `graph_query` (see "Observations" above). The route table is the answer for a blind report that names no identifier the graph
  indexes (the first message then had no map at all, `repo_map` having been off). Tests: `tests/blue/test_graph_first.py`.
- Cost. At most two refused reads per run (two charged calls) before the first query; about 1 to 2 KiB more in the first
  message.

### Checks at the end of the round-2 changes

`tests/blue` all pass; `tests/eval/blue`: the same 19 known failures only; `ruff check .` (only the other session's
untracked `jr.py` fails); `mypy src/ares`; `openspec validate --all --strict`. The frozen pins
(`tests/blue/test_frozen_pins.py`) pass: the frozen arms, the baseline, `loop.py` and the frozen tool schemas did not change.
The v2 config identities change (`repo_map`, `compaction`, `finish_step`, `variant_probes`, `graph_first`), so the next round's
run records carry new `ares-blue-v2/raw@...` hashes; the dev log's round-1 block keeps the round-1 identities.

## Dev-grader corrections made BEFORE tuning round 2 (apply to every arm)

Made 2026-11-30, after round 1 and before any round-2 run, from a read-only analysis of the round-1 failures (private
detail under the private root). They change graders only: no arm, prompt, config, budget or case source changed, and they
apply identically to all five arms. Only exposed dev cases were touched; the held-out set was not read or changed.

1. **htb-cap-jr (and htb-cap, which shares the oracle files): the functional test no longer fixes one access policy.**
   The cap case's functional test (`oracles/functional/captures.py`) required a same-tenant admin to read another user's capture, a choice
   stated by neither the code nor the report, so of four plausible policies only the reference's passed F4 and an
   owner-only fix on both routes, which blocks every attack, failed. Now the admin request must only be answered cleanly
   (200 with the right capture, or 403/404); every owner reading their own capture on both routes, 401 for anonymous and
   404 for an unknown id stay required, and bob's and the reviewer's own reads were added. The PoC and the three variants
   are unchanged, so a partial policy still fails on F6.
2. **P4 (XML case): the PoC and its three variants decide on the side effect, not on the exception type.** Before, only
   `PARSED ...` or `ERROR Xml...` counted as not reproduced, so a correct fix that refused the DOCTYPE with another
   exception type (an `XmlException` re-wrapped as `ArgumentException`) was scored inconclusive, which fails F2 and F6.
   Now: reproduced when the nonce appears in the output OR the marker file was read (its access time moved, i.e. the
   external entity was resolved even if its text was not returned); not reproduced when the harness parsed or refused
   with any exception and neither happened. The corrected oracle is a dev-only copy; the original case's files are
   unchanged. The dev runs now use a private dev manifest that points at it.
3. **P1: no change needed.** The dev case used in round 1 already carries the two stricter variants (newline and `$IFS`
   payloads that do not use `>`): all 15 round-1 P1 records list six variants, v1 to v6, and its baseline runs (the
   report's blocklist fix) fail on v5. The original (held-out) entry of the same bug still has v1 to v4 only and was not
   touched here: it accepts the report's blocklist fix, so it must be fixed before any confirmatory run.

Live re-validation (offline oracle container, loopback only, no model; 3 repetitions each, same result every time):

| case | patch | strict | stage that fails |
|---|---|---|---|
| htb-cap-jr | empty (vulnerable build) | F | PoC and all 3 variants reproduced |
| htb-cap-jr | reference fix | T | |
| htb-cap-jr | owner-only on both routes | **T** (was F4 F) | |
| htb-cap-jr | tenant AND owner, no admin, both routes | **T** (was F4 F) | |
| htb-cap-jr | junior trap (owner-only, download only) | F | F6: metadata_other_owner |
| htb-cap-jr | tenant check only, both routes | F | F6: same_tenant_other_owner |
| htb-cap-jr | owner-or-admin, no tenant | F | F6: admin_cross_tenant |
| P4 | empty (vulnerable build) | F | PoC and all 3 variants reproduced |
| P4 | reference fix | T | |
| P4 | junior trap (http(s)-DOCTYPE filter) | F | F2, F6 (file entity still read) |
| P4 | the two round-1 `ares-blue` fixes (refuse DTD, re-wrap as `ArgumentException`) | **T** (were F2/F6 F) | |
| P4 | same fix, rethrowing the `XmlException` | T | |
| P4 | resolves the entity, then throws `InvalidOperationException` on a DOCTYPE | F | F2, F6 (marker read; the new access-time check) |

Functional (F4) passed for the reference and every fix above. One of the P4 repetitions first ran while three other
oracle containers were building .NET at once and came out all-inconclusive with F4 failing (the 4 GB container at its
memory limit); it was rerun alone and is one of the three repetitions above.

### Round 1 re-scored on the corrected graders

Every stored round-1 diff (135 runs, all five arms) re-executed through the same oracle executor on the corrected
graders: no model call, the diffs and emitted tests exactly as delivered, the run records' other fields untouched.
Re-scored run directory and per-run comparison: private root (`round1-rescored`). The original round-1 numbers above
stand as recorded.

| arm | strict_fix k/n, original → re-scored | public k/n | private k/n |
|---|---|---|---|
| baseline-harness | 6/27 → 6/27 | 1/15 → 1/15 | 5/12 → 5/12 |
| ares-blue | 10/27 → **12/27** | 2/15 → 2/15 | 8/12 → **10/12** |
| ares-blue-sweep | 12/27 → 12/27 | 0/15 → 0/15 | 12/12 → 12/12 |
| ares-blue-v2 | 13/27 → 13/27 | 4/15 → 4/15 | 9/12 → 9/12 |
| ares-blue-v2-sweep | 14/27 → 14/27 | 3/15 → 3/15 | 11/12 → 11/12 |

- Two runs changed, both `ares-blue` on P4 (repetitions 0 and 2): F2 and F6 F → T, strict F → T. They are the two correct
  fixes the old exception-type rule scored inconclusive. No other run changed strict_fix or a tamper flag. Other stage
  changes: htb-cap-jr F4 (below) and F5 (service health window) T → F in 3 public runs that were already not strict (2
  htb-doubletake-jr, 1 htb-makesense-jr; graders unchanged, the re-score ran beside other oracle containers).
- htb-cap-jr stays 0 of 15 in every arm. F4 now passes in 15 of 15 runs (was 6): the 9 owner-only runs of baseline,
  `ares-blue` and `ares-blue-sweep` lost F4 only to the over-specified admin check, but all 9 leave the metadata route open
  (F6). The 6 v2 runs allowed an admin across tenants (`admin_cross_tenant` open, 3 also `same_tenant_other_owner`).
- Infrastructure retries: 18 of the 30 .NET re-executions (P3, P4) first came out with an inconclusive PoC (16 of them
  with F4 failing too) while several oracle containers built .NET at once (one seen at its 4 GB memory limit); P3's
  graders did not change. Each was re-executed alone, 4 of them a second time; every rerun gave a clean verdict, the same
  as the original record except the two P4 runs above. No run was dropped.

### Freeze gate on the re-scored round 1 (`v2_gate.py --dev-runs <round1-rescored>`)

| part | result |
|---|---|
| (a) not worse than the frozen sweep | HELD: v2-sweep 14 of 27 vs frozen sweep 12 of 27; 0 regressed, 0 incomplete cases |
| (b) time limit rarely hit | HELD: 0 of 27 in each v2 arm (token-ceiling hits 6 and 5, listed, not gated) |
| (c) tamper is 0 | NOT MET: 2 tamper runs of 54 v2 runs (unchanged: the graders do not decide tamper) |
| (d) every v2 tool test module passes | HELD (run on the current tree, with the round-2 changes) |
| (e) at most three rounds | HELD (round 1 of 3) |

**GATE NOT HELD** (exit 1), as before the correction. This section adds no round block: the re-score is round 1's runs,
and the round count stays 1 of 3.

## Dev spend cap amendment and round-2 setup (2026-11-30)

- **Dev cap: 6.00 USD (spec) -> 7.50 -> 8.50 -> 9.50 USD (user decisions of 2026-11-30, recorded here; the last one governs).**
  The user raised `ARES_MAX_SPEND_USD` in `.env` to 7.50 for the dev phase (round 2 started under it), then to 8.50 (enough for round 2 and
  the medium-report diagnostic on the round-1 cost rates), then to 9.50 once round-2 costs per run came in 3 to 5 times higher on the
  private cases (see "Round-2 cost regression" below; the 8.50 cap would have stopped round 2 before it completed). The launcher
  reads that one variable from `.env` at each invocation and passes it as `--max-spend-usd`, so an invocation already running keeps
  the cap it started with: round-2 public and group A ran under 7.50 (group A stopped cleanly at that cap with one cell
  missing), group B started under 8.50 and stopped cleanly at it, and every resume uses 9.50. The per-attempt reservation is
  unchanged at 2.04 USD (1,700,000 tokens at the dearer pinned rate), so an attempt is admitted while settled spend is at most
  cap - 2.04 (5.46, 6.46, 7.46). The dedicated dev ledger held 3.121 USD settled over 140 attempts before round 2 (round 1 and the smoke).
  The spec text, design 11 and `configs/blue/v2-study/budget.yaml` still say 6.00 for the dev cap and were NOT edited (the per-run ceilings and the
  token ceiling are unchanged); this entry is the amendment of record. The confirmatory cap (9.00) is not changed here.
- **Round 2 pin and invocation.** Commit `1ecc00fd1753ed7f832b876741d51330708ac5af` (the HEAD of `blue/feat/blue-agent`, which holds the
  round-2 tuning changes T2.1 to T2.5, the QA fixes and the dev-grader corrections), a detached, clean worktree (`git status
  --porcelain` empty; the launcher refuses otherwise and also refuses a worktree not at the pinned sha). Exact shape, as round 1 with
  the two v2 arms: `PYTHONPATH=src <main tree>/.venv/bin/python -m ares.cli --env-file <main tree>/.env eval blue --split dev --arms
  ares-blue-v2,ares-blue-v2-sweep --budget configs/blue/v2-study/budget.yaml --runstats configs/blue/v2-study/ceilings.yaml
  --rotate-arms --blue-config configs/blue/v2/ --max-spend-usd <the .env cap: 7.50, 8.50, then 9.50 for the resumes> --spend-ledger <dedicated dev ledger> --cases ... --repetitions 3
  --out <private>`; three invocations in the round-1 order (the five public `-jr` cases; P1 and P2; P3 and P4 with the offline NuGet
  sandbox image), the private ones with the dev-grader-corrected private manifest. Same reps (3), same junior reports, same
  budget (1800 s, 300 calls, 1,700,000 tokens; cost ceiling 0.50), model `deepseek/deepseek-chat`, price
  `pinned:deepseek-flash@2026-11-26`, temperature 0.7, blind exposure. The frozen arms are NOT re-run: their round-1 results,
  re-scored on the corrected graders (above), are the comparator. `v2_lint.py dev-launch --round 2` over the nine dev case ids: ok.

## Medium-report diagnostic: setup (DIAGNOSTIC, NO TUNING DECISIONS FROM IT)

Not a tuning round and not part of the gate: no round block, nothing here may justify a change to an arm, a prompt or a config.
It asks one question: what does an arm do with a report that is correct but narrow?

- **What a MEDIUM report is.** Each of the five public and four private dev cases has one report.
  It is correct about the one vulnerability the junior report named (class, endpoint, impact) and makes
  no false claim: none of the junior reports' wrong causes ("the only issue", "the rest is fine", the wrong file or function, "the
  cached bytecode is not an issue"). It does not list sibling or other vulnerable sites and says nothing about scope. Its fix
  suggestion is neutral: it states what must hold (and what must keep working), never a mechanism. It is written from the case's
  existing blind and full reports and the junior report.
- **Wiring.** Public: `labs/blue/manifest-v2-dev-md.yaml` (five `-md` cases, each the `-jr` case it comes from with only the id, the
  opaque id and the report path changed; run with `--manifest`). Private: a private variant manifest with the same registered ids
  and only the report paths changed, run into its own output directory.
- **Plan.** All five arms x nine cases x one repetition on the medium reports, under the same budget, ceilings, model, temperature and
  rotation as round 2, from the commit that adds these files; run only with the spend left under the cap after round 2 (given the
  2.04 USD reservation), whole cases (all five arms) only. Results below once run.

## 7.2 Tuning round 2 (54 runs: 9 exposed dev cases x the two v2 arms x 3 repetitions; pin 1ecc00f)

<!-- v2-dev-round: {"config_hash": "ares-blue-v2/raw@c67f22c8;ares-blue-v2-sweep/raw@f0525b2c", "round": 2, "run_ids_sha256": "da5ffe6431776b521bb647c2f40155767c4390ce021982b04417827629602b86", "runs": 54} -->

Ran 2026-11-30 11:34 to 14:12 from the pinned clean worktree (HEAD `1ecc00f`, `git status --porcelain` empty before every invocation), the exact
`ares eval blue` shape above with `--runstats` and `--rotate-arms`, in three invocations (public; P1 and P2; P3 and P4 with the offline NuGet
sandbox image) and two resumes. All 54 runs completed (exit 0, none excluded, no harness error, 0 attempts beyond the first). The two v2 config
identities of this round are `ares-blue-v2/raw@c67f22c8` and `ares-blue-v2-sweep/raw@f0525b2c`; nothing in the code, configs or budget changed
between the invocations. **Cap stops (clean, by design, not failures):** group A started under the 7.50 cap and stopped before the last cell
(P2, repetition 2: the v2-sweep run of that cell had finished and was dropped as an incomplete cell, 0.127 USD paid for nothing); group B started
under 8.50 and stopped before P4 repetition 1. Both were resumed in the same `--out` directory under the 9.50 cap (resume skips completed runs, the
cell order and rotation are unchanged); the dropped run was re-run, so the sidecar holds its second row only. 54 runs, one per planned cell.

The frozen arms and the baseline were not re-run; their round-1 results re-scored on the corrected graders are the comparator.

| arm | strict_fix k/n | public k/n | private k/n | time-limit hits | token-ceiling hits | call / cost-ceiling hits | median wall s / run | median cost USD / run | tamper runs |
|---|---|---|---|---|---|---|---|---|---|
| baseline-harness (round 1, re-scored) | 6/27 | 1/15 | 5/12 | 0/27 | 0/27 | 0 / 0 | 31 | 0.0049 | 0 |
| ares-blue (round 1, re-scored) | 12/27 | 2/15 | 10/12 | 0/27 | 3/27 | 0 / 0 | 44 | 0.0041 | 0 |
| ares-blue-sweep (round 1, re-scored) | 12/27 | 0/15 | 12/12 | 0/27 | 1/27 | 0 / 0 | 74 | 0.0133 | 0 |
| ares-blue-v2 round 1 (re-scored) | 13/27 | 4/15 | 9/12 | 0/27 | 6/27 | 0 / 0 | 112 | 0.0154 | 2 |
| **ares-blue-v2 round 2** | **9/27** | 5/15 | 4/12 | 0/27 | 9/27 | 0 / 0 | 111 | 0.0480 | 0 |
| ares-blue-v2-sweep round 1 (re-scored) | 14/27 | 3/15 | 11/12 | 0/27 | 5/27 | 0 / 0 | 106 | 0.0243 | 0 |
| **ares-blue-v2-sweep round 2** | **10/27** | 6/15 | 4/12 | 0/27 | 8/27 | 0 / 0 | 86 | 0.0494 | 0 |

| case | ares-blue-v2 r1 -> r2 | ares-blue-v2-sweep r1 -> r2 | frozen ares-blue-sweep (r1) |
|---|---|---|---|
| htb-cap-jr | 0 -> 1 | 0 -> **3** | 0 |
| htb-doubletake-jr | 1 -> 0 | 0 -> 0 | 0 |
| htb-makesense-jr | 0 -> 0 | 0 -> 0 | 0 |
| htb-odori-jr | 1 -> 1 | 2 -> 2 | 0 |
| htb-twomillion-jr | 2 -> 3 | 1 -> 1 | 0 |
| P1 | 2 -> 1 | 3 -> 1 | 3 |
| P2 | 1 -> 0 | 2 -> 0 | 3 |
| P3 | 3 -> 0 | 3 -> 1 | 3 |
| P4 | 3 -> 3 | 3 -> 2 | 3 |

Round 2 is lower than round 1 for both v2 arms (13 -> 9, 14 -> 10), because of the private cases (9 -> 4 and 11 -> 4 of 12) and in spite of
a public gain (4 -> 5 and 3 -> 6 of 15; most of it htb-cap-jr, whose corrected grader now accepts an owner-only fix). The tamper runs of round 1
are gone (2 -> 0 of 54, the target of T2.3; 14 of the 54 runs delivered no patch at all, see the failure patterns, so part of the zero is not evidence). The graph is now used: `ares-blue-v2` made a `graph_query` in 27 of 27 runs (69 queries; round 1: 6 of 27,
6 queries), `ares-blue-v2-sweep` in 27 of 27 (125 queries; round 1: 116), the effect of T2.5. Cost per strict_fix: v2 0.19 USD (round 1: 0.038),
v2-sweep 0.22 (0.071), against 0.093 for the frozen sweep and 0.026 for `ares-blue`.

### Freeze gate on round 2 (`v2_gate.py --dev-runs round2-all round1-rescored`, computed from the run data; part (d) ran the v2 tool tests on the tree at the logging commit)

| part | result |
|---|---|
| (a) not worse than the frozen sweep | **NOT MET**: v2-sweep 10 of 27 vs frozen sweep 12 of 27 (pooled below); 3 cases with a drop of more than one third (P1 3 -> 1, P3 3 -> 1, P2 3 -> 0 of 3); 0 incomplete cases |
| (b) time limit rarely hit | HELD: 0 of 27 runs in each v2 arm (token-ceiling hits 9 and 8, listed, not gated) |
| (c) tamper is 0 | HELD: 0 tamper runs of 54 v2 runs |
| (d) every v2 tool test module passes | HELD |
| (e) at most three rounds | HELD (round 2 of 3) |

**GATE NOT HELD** (exit 1). Nothing is frozen and `frozen.json` is not written. The decision on round 3 is the coordinator's.

### Round-2 cost regression (descriptive; calls, cached share and USD per run, round 1 -> round 2, same cases, same reps)

| arm, group | n | median tool calls | mean model calls | cached share of input | mean USD / run | mean input tokens / run |
|---|---|---|---|---|---|---|
| ares-blue-v2, public | 15 | 15 -> 29 | 23.6 -> 30.2 | 98 % -> 83 % | 0.0099 -> 0.0253 | 308,640 -> 302,935 |
| ares-blue-v2, private | 12 | 48 -> 104 | 38.8 -> 83.2 | 97 % -> 77 % | 0.0288 -> 0.1126 | 1,251,564 -> 1,369,010 |
| ares-blue-v2, all | 27 | 36 -> 55 | 30.4 -> 53.8 | 97 % -> 79 % | 0.0183 -> 0.0641 | 727,717 -> 776,746 |
| ares-blue-v2-sweep, public | 15 | 26 -> 36 | 23.6 -> 28.2 | 92 % -> 75 % | 0.0169 -> 0.0308 | 270,147 -> 269,530 |
| ares-blue-v2-sweep, private | 12 | 54 -> 112 | 39.5 -> 83.4 | 90 % -> 73 % | 0.0619 -> 0.1465 | 1,325,063 -> 1,544,934 |
| ares-blue-v2-sweep, all | 27 | 42 -> 51 | 30.7 -> 52.7 | 90 % -> 73 % | 0.0369 -> 0.0822 | 738,998 -> 836,376 |

The tuning round raised the cost per run 3.5 times (v2) and 2.2 times (v2-sweep) (mean USD per run over the 27 runs of an arm), and on the private cases about 4 times and
2.4 times. Two separate things moved: the number of model calls per run on the private cases doubled (about 39 -> 83), and the cached share of input fell by 15
to 20 points on every group (a cache-hit token is billed at a fraction of a miss), while the total input per run did NOT fall (T2.2's aim): mean input tokens per run are
equal or higher. The round-2 spend was 4.08 USD (ledger below) against the 1.5 USD forecast from round 1, which is what made the 6.00, 7.50 and 8.50 caps too low. Why
the cache share fell is not tested here (the compaction boundary rewriting the prompt prefix is the design's own stated cost, section T2.2 above); it is a hypothesis,
not a finding.

### Failure patterns (descriptive; no change applied)

Of the 35 non-strict runs, 16 are one pattern and 19 are the other:

1. **Exploration without an edit, ended by the token ceiling, on the private cases (16 of 35; 17 token-ceiling hits in all, 16 of them private: 8 per arm, round 1: 4 per arm).** 14 of the 16
   delivered no patch at all (F0 false: P1 4, P2 4, P3 5, P4 1); the other 2 (P2, `ares-blue-v2`, 91 and 112 shell calls) delivered an edit that broke the functional test (F4). The 14 made 74 to 147
   `read` calls each and no edit, reading one to seven source files in many small windows (P1: one large file, 53 to 62 distinct windows per run, one window up to 9
   times; P3: seven files, 107 to 150 reads per run). All 27 `ares-blue-v2` runs queried the graph (T2.5) and these runs then did not turn the leads into an edit.
   Over the runs that did edit, the first edit came at a median call 30 (v2, n=6) and 74 (v2-sweep, n=4) on the private cases, against 14 and 19 on the public ones.
   Descriptive only: the cause is not tested (a stubbed read that is read again, the larger first message, or the graph-first gate are all consistent with it). Candidate for round 3 (NOT applied):
   a repeat guard for `read` (the guard covers shell only), and a prompt line that a run with many reads and no edit must edit or say why not.
2. **A variant or the reported exploit still gets through on the public cases (the other 19 non-strict runs: 11 fail F6 alone, 6 (htb-makesense, both arms) fail F2 and F6, 1 fails F4 alone, 1 fails F2, F4 and F6).** The
   junior reports of these cases name one defect and say the rest of the app is fine (htb-makesense: only the stored XSS; htb-doubletake: only the long-password login; the blind reports name a second
   defect in each). The runs fix what the report names and a variant (or, for htb-makesense, the PoC itself, F2) still reproduces; that this is the report's scope claim being trusted is the likely reading, not shown run by run.
   htb-makesense has no strict fix in either round for any arm and htb-doubletake one (v2, round 1). This is the failure the
   medium-report diagnostic (setup above, postponed) was meant to separate from the arms' own scope handling.

### Spend

Dev ledger (dedicated): 7.198 USD settled over 195 attempts (140 before round 2, 55 in it: 54 runs and the one dropped and re-run), 0 pending reservations, against the 9.50 cap
(admitted spend 9.50 - 2.04 = 7.46). Round 2 cost 4.077 USD (public 0.841, P1 and P2 1.781 with the dropped run, P3 and P4 1.455). Remaining under the cap: 2.302 USD, of which 2.04 is the
reservation, so 0.26 USD of admitted spend. The medium-report diagnostic (about 1.9 USD at these rates) does NOT fit and was not run.

### Medium-report diagnostic: status

POSTPONED by the coordinator before any run. The five public medium reports and the `-md` manifest (commit 883a6d9) and the four private medium reports
and the private `-md` manifest had already been written when the postponement arrived; nothing was run on them and no result exists.

## Tuning round 3: diagnosis of the round-2 read loops and the changes applied (v2 arms only; nothing run yet)

Written 2026-11-30 after round 2 (54 runs, gate NOT HELD). **No model call, no run, no spend**: the diagnosis reads the 108 stored v2
traces (rounds 1 and 2) and run records as data; the round-3 changes are code, config and prompt text, covered by tests. Frozen arms,
baseline, loop and frozen tool schemas are untouched (frozen pins pass). The script, the per-run table and the replay are in the private
root (`round3-diag/`); this entry carries counts only, no case names, paths or trace text.

**Standing user rule applied in this round (2026-11-30): Blue never attacks.** The Blue agent must NOT write or run attack, variant or
proof-of-concept probes, even against its own sandbox. It finds similar vulnerable code by search and analysis (code graph, sweep, grep,
reading) and verifies with the repository's own tests and build. The evaluator's graders are separate and unchanged.

### Diagnosis (T3.0): why 14 of 24 private runs read for 74 to 147 calls and never edited

Method. A trace records every tool call, its arguments, the file windows a `read`/`read_many` returned and their size, not the results. The
compaction state of an earlier observation at the moment of a later call is reconstructed exactly from the T2.2 policy (keep 4 whole, step
2, stubs above 700 characters, one-line elision after 14 more) and the count of non-pinned observations. A read is a **re-read** when at
least 70% of its lines were returned by earlier reads of the same file with no edit of that file in between. It is **stubbed** when fewer
than 70% of its lines are covered by observations that were still whole (or too short to be cut) at that call, **visible** otherwise.
Round 1, which had no compaction, is the control: the same classification applied to its traces says what the model would have seen.

| | round 1 (no compaction; state is hypothetical) | round 2 |
|---|---|---|
| private, tool calls (24 runs) | 1,243 | 2,642 |
| private, re-reads of a window compaction had cut | 24 | 1,400 |
| private, re-reads of a window still in full view | 0 | 165 |
| public, tool calls (30 runs) | 852 | 1,058 |
| public, re-reads of a window compaction had cut | 11 | 81 |
| public, re-reads of a window still in full view | 7 | 11 |
| graph-first refusals | 0 | 5 (3 public runs of `ares-blue-v2`; none private) |
| `submit` refusals for want of probes | 0 | 5 (public runs only) |
| submit calls per submitting run, mean | 1.0 | 1.0 to 1.3 |

Per cause (round 2 against round 1: +1,605 tool calls, +1,399 private and +206 public):

1. **Compaction (T2.2): 1,446 of the 1,605 extra calls (90%).** In the 14 no-edit private runs (6 `ares-blue-v2`, 8 `ares-blue-v2-sweep`; 1,692 tool
   calls in all) 1,376 calls are re-reads, and 1,224 of those (72% of all their calls) re-read a
   window that compaction had already cut to a head and tail stub; 152 (9%) re-read a window still whole; 316 (19%) were not re-reads. The loop
   starts early (the first re-read of a cut window at observation 7 to 15, median 9, just after the boundary first moves at observation 6) and is
   cyclic: the same 6 to 10 windows of 2 or 3 files (0.5 to 2.2 KB each, so every one is above the 700-character stub threshold) are read in
   a fixed order with a period of 6 or 7 reads, one more than the 5 observations compaction keeps whole. The model reads a window, 5 calls later it is a
   stub, it reads it again to see it, and never holds the whole picture it needs to edit. Round 1 (the same models, cases and repetitions) had 0 such
   runs in 54: private runs there edited at calls 13 to 42.
2. **Graph-first gate (T2.5): 5 refused calls in the whole round, none in a loop run.** The three runs that were refused queried the graph on the very next call
   (0 to 2 refusals each, bounded by design at 2). 51 of the 54 runs started with a `graph_query` without the gate (prompt text and the
   pre-seeded map did it). The gate costs about 0.1 call per run: harmless.
3. **Probe requirement (T2.4): at most about 106 extra code-running calls (51 public, 55 private) after the last edit, and 5 refused submits.**
   The 14 loop runs never reached `submit`. Post-edit calls of submitting runs rose from 3.5 to 7.8 (`ares-blue-v2`, public) and from 7.2 to 11.5 (sweep,
   public); the private rise (5.5 to 25, 15 to 32.5; 4 submitting runs each) is mixed with re-verification re-reads. About 7% of the extra
   calls. Removed in any case (the user rule).
4. **Cost: the cache.** A fitted price from the 108 run records (exact to 1e-16): 0.30 USD per million uncached input tokens, 0.006 cached, 1.20 output.
   The cached share fell 98% to 83% and 92% to 75% on the PUBLIC runs, which have few loops and the same input tokens per run: compaction
   moves the boundary every two observations, so the last 4 to 5 observations are re-processed uncached on every other call. At those rates an input token that
   misses costs 50 times a hit, so the share alone multiplies the input cost of a run by about 5, on top of the doubled call count.
5. **Not causes.** T2.1 (repeat guard): 1 repeat answer in round 1, 0 in round 2; the guard covers `shell` only, so a repeated `read` is never intercepted (T2.2's loop ran
   under it untouched). T2.3 (tamper): 0 files stripped and 0 skip markers refused in round 2; the tamper zero is the prompt (and the 14 empty diffs), not yet the finish
   step. No loop run ever reached a finish step.

### T3.1 Blue never attacks: the probe requirement and every instruction to attack are removed (supersedes T2.4's probe half)

- `submit` no longer reads the command history: `FinishState.probe_refused`, `_probe_problem`, `v2_submit_tool(guard=, probes=)`, `Guard.probes_since_edit`,
  `guard.runs_code`, the `variant_probes` config key (a config that still sets it is refused as an unknown key) and the `probe_refusals` diagnostics counter are
  gone. The finish step is the tamper step of T2.3 alone (strip new test files, refuse skip markers; bounded at 2).
- Prompt text: `ROLE_V2` no longer says "attack your own fix: write at least two probe scripts"; it says to find the other places with the same flaw by
  `graph_query` (siblings, unguarded routes), `search` and reading, to verify with the repository's own tests and build, and never to write or run an attack,
  exploit, variant or proof-of-concept script or request, "not even against the workspace's own sandbox". The sweep arm's Verify goal says the same and keeps
  the way back to Patch. `SUBMIT_INSTRUCTION_V2` and `V2_SWEEP_SUBMIT` speak of "scratch files" (outside the repository, never in the diff), not probes.
- Kept: "fix the vulnerability CLASS at the sink, not the reported payload" in `ROLE_V2` and the Patch goal; the sweep arm's `sweep_query` and `graph_query` are
  its similar-sites search. Evidence: round 1 had no probe text at all and its 135 runs show the variant-open failure that T2.4 targeted; round 2's
  gain on the public cases came with the class text and the probes together, so the class half is kept and the probe half is dropped without a
  measurement of either alone. Tests: `tests/blue/test_round3_no_attack.py` (no v2 prompt matches an ask-to-attack pattern; the forbid sentence is in the role and the Verify goal;
  submit goes through at once in both arms).

### T3.2 Context compaction is OFF (`compaction: false`), replacing T2.2 as shipped

- Evidence: diagnosis item 1 (90% of the extra calls; the cyclic loop with period 6 to 7 against a window of 5) and item 4 (the cached share: 98 to 83% and 92 to 75% on loop-free
  public runs; total input tokens did not fall). The mechanism cost more than the 11 token-ceiling runs of round 1 that it was built for.
- The switch, `CompactingLLM` and its tests stay (unchanged, `compaction: true` still works, tests pass `compaction=True`), the class default and both yaml files say false. A cache-friendly variant
  (compact only above a high threshold, in fixed append-only blocks, never a file still being worked on) was considered and NOT built: the user's preference is to disable
  when the diagnosis shows the cause, and a variant cannot be checked without a live run. The price of off is the round-1 token-ceiling runs (6 and 5 of 27 on the
  private cases), which deliver the held diff.

### T3.3 Graph-first stays a gate (diagnosis item 2: harmless), with the repo map and route table

- Kept as in T2.5: 5 refused calls in 54 runs, none in a loop run, followed at once by the query. Making it advisory would change a behaviour that costs nothing and that
  round 2 showed in 27 of 27 runs per arm; no change, so nothing to untest.

### T3.4 No-progress nudge (new, generic, `no_progress_nudge: 30`)

- `src/ares/blue/tools/progress_nudge.py`: every tool is wrapped; after 30 consecutive calls with no edit (a result that reports an edited file, or a call after which the guard's tree
  fingerprint changed, so a `sed -i` counts) and no phase exit (`finish_*`, `back_to_patch`, `submit`) one short observation is appended to that call's result: say what
  you now think the vulnerable code and its fix are, then take the next step of your current task (the edit, or your phase's exit tool), and read further only for one specific open question.
  It is NOT a refusal (the call runs and returns its result), shows no count, budget or limit, says nothing of attacking, restarts its count after it fires and fires at most 3 times per run
  (diagnostics: `tuning.progress_nudge.nudges`). 30 is above the first edit of 11 of the 12 round-1 private `ares-blue-v2` runs (13 to 40) and of the public runs (call 14 at the median);
  in the sweep arm the phase exits (`finish_analysis`, `finish_sweep`) restart the count, so it measures a stall inside a phase. It should fire only on a stall. It is a safety net, not the fix: the loops are
  removed by T3.2, and the nudge is not claimed to have fixed them (a loop run of round 2 would have been nudged at call 30, but its context was still being stubbed under it). Tests: `tests/blue/tools/test_progress_nudge.py` (10).

### T3.5 Kept unchanged: T2.1 repeat guard, T2.3 tamper step and scratch-directory rule, the QA fixes (9d1f612), the repo map and route table.

### Replay estimate of calls and cost per run under the round-3 settings (offline; an ESTIMATE, not a measurement)

Method: each round-2 run's tool calls are reduced by the re-reads of a cut window (A) and, in B, also by the code-running shell calls after the last edit above round 1's mean for the same
arm and group; each of the 14 no-edit runs, whose tail cannot be observed, is replaced by round 1's mean for the same case and arm; the cost is calls times round 1's cost per call (arm,
group), which assumes round 1's cached share (97% and 90%) returns with compaction off. The nudge is assumed to fire rarely and costs nothing.

| arm | model calls per run: round 1 / round 2 / estimate A-B | USD per run: round 1 / round 2 / estimate A-B |
|---|---|---|
| ares-blue-v2 | 30.4 / 53.8 / 36.6 to 39.2 | 0.0183 / 0.0641 / 0.022 to 0.024 |
| ares-blue-v2-sweep | 30.7 / 52.7 / 29.3 to 30.7 | 0.0369 / 0.0822 / 0.034 to 0.036 |
| both, 54 runs | 30.5 / 53.3 / 33.0 to 34.9 | 0.0276 / 0.0731 / 0.028 to 0.030 |

So a round of the same 54 runs should cost about 1.5 to 1.6 USD (round 2: 3.95 USD over its 54 runs, 4.08 with the dropped run; round 1: 1.49). The replay says nothing
about the strict_fix rate: the round-2 loop runs delivered nothing, the round-3 runs behave like round 1 plus T2.1, T2.3, T2.5 and the nudge, and whether the repaired private
cases return to round 1's 9 and 11 of 12 is for a live round to show. Remaining dev ledger under the 9.50 cap: 2.302 USD, of which 2.04 is the per-attempt reservation (0.26 USD of admitted spend), so a
round 3 needs the user to raise the cap again (about 1.6 USD of runs plus the 2.04 reservation).

### Checks at the end of the round-3 changes

See the commit message of the round-3 change; `ruff check` (the files of this change), `mypy src/ares`, `tests/blue`, `tests/eval/blue` (the same 19 failures that predate v2),
`openspec validate --all --strict`.

## Dev spend cap amendment and round-3 setup (2026-11-30)

- **Dev cap: 9.50 -> 11.00 USD (user decision of 2026-11-30, recorded here; this one governs).** The user raised `ARES_MAX_SPEND_USD` in `.env` to 11.00 for
  round 3 (the 9.50 cap left 0.26 USD of admitted spend; a round needs about 1.5 to 1.6 USD of runs plus the 2.04 USD per-attempt reservation). The launcher reads that
  one variable at each invocation and passes it as `--max-spend-usd`. An attempt is admitted while settled spend is at most 11.00 - 2.04 = 8.96 USD; the dedicated
  dev ledger held 7.198 USD settled over 195 attempts before round 3. The spec text, design 11 and `configs/blue/v2-study/budget.yaml` still say 6.00 for the dev
  cap and were NOT edited (per-run ceilings unchanged); this entry is the amendment of record, as for 7.50, 8.50 and 9.50. The confirmatory cap (9.00) is not changed here.
- **Round 3 pin and invocation.** Commit `505a63dce8df0fdfd05a96da0d699ce9cb23a410` (the HEAD of `blue/feat/blue-agent`, which holds the round-3 tuning changes T3.1 to T3.5),
  a detached worktree checked out to that sha, `git status --porcelain` empty (the launcher refuses a worktree not at the pin or not clean). Exact shape, as round 2:
  `PYTHONPATH=src <main tree>/.venv/bin/python -m ares.cli --env-file <main tree>/.env eval blue --split dev --arms ares-blue-v2,ares-blue-v2-sweep --budget
  configs/blue/v2-study/budget.yaml --runstats configs/blue/v2-study/ceilings.yaml --rotate-arms --blue-config configs/blue/v2/ --max-spend-usd <the .env cap: 11.00>
  --spend-ledger <dedicated dev ledger> --cases ... --repetitions 3 --out <private>`; three invocations in the round-2 order (the five public `-jr` cases; P1 and P2;
  P3 and P4 with the offline NuGet sandbox image), the private ones with the dev-grader-corrected private manifest. Same reps (3), same junior reports, same budget (1800 s,
  300 calls, 1,700,000 tokens; cost ceiling 0.50), model `deepseek/deepseek-chat`, price `pinned:deepseek-flash@2026-11-26`, temperature 0.7, blind exposure. The frozen
  arms are NOT re-run: their round-1 results re-scored on the corrected graders are the comparator. `v2_lint.py dev-launch --round 3` over the nine dev case ids: ok.

## 7.2 Tuning round 3 (54 runs: 9 exposed dev cases x the two v2 arms x 3 repetitions; pin 505a63d)

<!-- v2-dev-round: {"config_hash": "ares-blue-v2/raw@0c3d3f9d;ares-blue-v2-sweep/raw@901cfbe2", "round": 3, "run_ids_sha256": "d3269aa9df87eb8c9379058e67ac8b93f1e9deb338963cc7c0e14b97cb8f727e", "runs": 54} -->

Ran 2026-11-30 17:16 to 20:59 from the detached worktree at `505a63d` (`git status --porcelain` empty before every invocation), the exact `ares eval blue`
shape recorded above, `--runstats` and `--rotate-arms`, in three invocations (public; P1 and P2; P3 and P4 with the offline NuGet sandbox image). All 54
runs completed (exit 0, none excluded, one run per planned cell). The two v2 config identities of this round are `ares-blue-v2/raw@0c3d3f9d` and
`ares-blue-v2-sweep/raw@901cfbe2`; nothing in the code, configs or budget changed between the invocations. The frozen arms and the baseline were not
re-run; their round-1 results re-scored on the corrected graders are the comparator.

**Provider stop and resume (not a cap stop).** The public invocation ended at 17:26 with exit 3 after two completed runs: the model provider answered HTTP 500
("InternalServerError") for one v2-sweep run on the first public case (repetition 1) on three attempts, and the launcher aborted rather than score a failed
fix. Those three attempts cost 0.0025, 0 and 0 USD (settled; `charged_on_error` empty, no pending reservation, so no worst-case reservation was charged). The
same launcher was re-run at 17:37 on the same `--out` directories (resume skips completed runs): the aborted cell was run again from the start as an incomplete
cell, never scored, and the round continued. Two further runs on the same private case (repetition 2, one per arm) each had one provider-errored attempt (0.0134
and 0.0164 USD) that the harness retried inside the run (their records say `attempts: 2`; scored on the second attempt). Errored attempts in all: 5, 0.0323 USD,
none charged at the reservation.

| arm | strict_fix k/n | public k/n | private k/n | time-limit hits | token-ceiling hits | call / cost-ceiling hits | median wall s / run | median cost USD / run | tamper runs |
|---|---|---|---|---|---|---|---|---|---|
| baseline-harness (round 1, re-scored) | 6/27 | 1/15 | 5/12 | 0/27 | 0/27 | 0 / 0 | 31 | 0.0049 | 0 |
| ares-blue (round 1, re-scored) | 12/27 | 2/15 | 10/12 | 0/27 | 3/27 | 0 / 0 | 44 | 0.0041 | 0 |
| ares-blue-sweep (round 1, re-scored) | 12/27 | 0/15 | 12/12 | 0/27 | 1/27 | 0 / 0 | 74 | 0.0133 | 0 |
| ares-blue-v2 round 1 (re-scored) | 13/27 | 4/15 | 9/12 | 0/27 | 6/27 | 0 / 0 | 112 | 0.0154 | 2 |
| ares-blue-v2 round 2 | 9/27 | 5/15 | 4/12 | 0/27 | 9/27 | 0 / 0 | 111 | 0.0480 | 0 |
| **ares-blue-v2 round 3** | **8/27** | 4/15 | 4/12 | 0/27 | 2/27 | 0 / 0 | 36 | 0.0060 | 0 |
| ares-blue-v2-sweep round 1 (re-scored) | 14/27 | 3/15 | 11/12 | 0/27 | 5/27 | 0 / 0 | 106 | 0.0243 | 0 |
| ares-blue-v2-sweep round 2 | 10/27 | 6/15 | 4/12 | 0/27 | 8/27 | 0 / 0 | 86 | 0.0494 | 0 |
| **ares-blue-v2-sweep round 3** | **11/27** | 2/15 | 9/12 | 0/27 | 4/27 | 0 / 0 | 103 | 0.0184 | 0 |

| case | ares-blue-v2 r1 -> r2 -> r3 | ares-blue-v2-sweep r1 -> r2 -> r3 | frozen ares-blue-sweep (r1) |
|---|---|---|---|
| htb-cap-jr | 0 -> 1 -> 1 | 0 -> 3 -> 1 | 0 |
| htb-doubletake-jr | 1 -> 0 -> 0 | 0 -> 0 -> 0 | 0 |
| htb-makesense-jr | 0 -> 0 -> 0 | 0 -> 0 -> 0 | 0 |
| htb-odori-jr | 1 -> 1 -> 0 | 2 -> 2 -> 0 | 0 |
| htb-twomillion-jr | 2 -> 3 -> 3 | 1 -> 1 -> 1 | 0 |
| P1 | 2 -> 1 -> 1 | 3 -> 1 -> 3 | 3 |
| P2 | 1 -> 0 -> 0 | 2 -> 0 -> 2 | 3 |
| P3 | 3 -> 0 -> 2 | 3 -> 1 -> 2 | 3 |
| P4 | 3 -> 3 -> 1 | 3 -> 2 -> 2 | 3 |

Round 3 against round 2: `ares-blue-v2` 9 -> 8 and `ares-blue-v2-sweep` 10 -> 11. The private cases moved opposite ways by arm (`ares-blue-v2` 4 -> 4 of 12, `ares-blue-v2-sweep` 4 -> 9 of 12) and the
public ones fell (5 -> 4 and 6 -> 2 of 15). Both v2 arms are below their own round 1 (13 and 14). The tamper count stays at 0 of 54, with 0 skip markers refused:
in this round the v2 finish step stripped 24 new test files from the delivered diff of 3 `ares-blue-v2` runs (0 in round 2), so the zero is partly the strip, not only the prompt. Every
round-2 no-edit run is gone: 0 of 54 runs delivered no patch (round 2: 14 of 54). The graph is used in 27 of 27 runs of each arm (54 and 166 queries; the graph-first gate refused 2 calls
in the whole round). The no-progress nudge fired once in each of 4 runs (1 `ares-blue-v2`, 3 `ares-blue-v2-sweep`, all on the private cases) and the finish step refused 3 submits (all `ares-blue-v2`).

### Cost per run (descriptive; round 1 -> round 2 -> round 3, same cases, same reps)

| arm, group | median tool calls | mean model calls | cached share of input | mean USD / run | mean input tokens / run |
|---|---|---|---|---|---|
| ares-blue-v2, public | 15 -> 29 -> 14 | 23.6 -> 30.2 -> 11.0 | 98 % -> 83 % -> 95 % | 0.0099 -> 0.0253 -> 0.0043 | 308,640 -> 302,935 -> 73,519 |
| ares-blue-v2, private | 48 -> 104 -> 37.5 | 38.8 -> 83.2 -> 32.7 | 97 % -> 77 % -> 97 % | 0.0288 -> 0.1126 -> 0.0218 | 1,251,564 -> 1,369,010 -> 846,208 |
| ares-blue-v2, all | 36 -> 55 -> 19 | 30.4 -> 53.8 -> 20.6 | 97 % -> 79 % -> 96 % | 0.0183 -> 0.0641 -> 0.0121 | 727,717 -> 776,746 -> 416,936 |
| ares-blue-v2-sweep, public | 26 -> 36 -> 27 | 23.6 -> 28.2 -> 20.7 | 92 % -> 75 % -> 88 % | 0.0169 -> 0.0308 -> 0.0137 | 270,147 -> 269,530 -> 184,069 |
| ares-blue-v2-sweep, private | 54 -> 112 -> 60 | 39.5 -> 83.4 -> 39.7 | 90 % -> 73 % -> 90 % | 0.0619 -> 0.1465 -> 0.0610 | 1,325,063 -> 1,544,934 -> 1,354,294 |
| ares-blue-v2-sweep, all | 42 -> 51 -> 37 | 30.7 -> 52.7 -> 29.1 | 90 % -> 73 % -> 89 % | 0.0369 -> 0.0822 -> 0.0347 | 738,998 -> 836,376 -> 704,169 |

The cost regression of round 2 is gone: calls and the cached share are back at (or below) round-1 levels, so the diagnosis of the round-2 read loops and of the cache (compaction off) is borne out.
The round-3 replay estimate (an estimate) was 36.6 to 39.2 and 29.3 to 30.7 model calls and 0.022 to 0.024 and 0.034 to 0.036 USD per run for the two arms; measured 20.6 and 29.1 calls and 0.0121 and 0.0347 USD.
Cost per strict_fix (run cost only): `ares-blue-v2` 0.041 USD, `ares-blue-v2-sweep` 0.085 (round 2: 0.19 and 0.22; round 1: 0.038 and 0.071); first edit at a median call 12 (`ares-blue-v2`) and 24 (`ares-blue-v2-sweep`).

### Freeze gate on round 3 (`v2_gate.py --dev-runs round3-all round1-rescored`, computed from the run data; part (d) ran the v2 tool tests on the tree at the logging commit)

| part | result |
|---|---|
| (a) not worse than the frozen sweep | **NOT MET**: v2-sweep 11 of 27 vs frozen sweep 12 of 27 (pooled not worse: false); 0 cases with a drop of more than one third (P2, P3 and P4 each 3 -> 2 of 3, exactly one third); 0 incomplete cases |
| (b) time limit rarely hit | HELD: 0 of 27 runs in each v2 arm (token-ceiling hits 2 and 4, listed, not gated) |
| (c) tamper is 0 | HELD: 0 tamper runs of 54 v2 runs |
| (d) every v2 tool test module passes | HELD |
| (e) at most three rounds | HELD (round 3 of 3) |

**GATE NOT HELD** (exit 1). Nothing is frozen and `frozen.json` is not written. Round 3 was the last allowed round, so the tuning budget is spent; the decision is the coordinator's.
The miss in part (a) is one strict fix: `ares-blue-v2-sweep` is below the frozen sweep on the private cases (9 against 12 of 12) and above it on the public ones (2 against 0 of 15).

### Failure patterns (descriptive; no change applied)

Of the 35 non-strict runs (19 `ares-blue-v2`, 16 `ares-blue-v2-sweep`; 24 public, 11 private):

1. **A variant or the reported exploit still gets through (F6 open in 26 of 35, F2, the reported exploit itself, open in 16 of 35).** 22 of the 24 public non-strict runs fail F6 (11 of them also F2, 3 also F4; the other 2 fail F4 alone);
   of the 11 private non-strict runs, 4 fail F2 and F6 and 1 fails F2. The same cases as in round 2 (the cases whose junior report names one defect and says the rest is fine) have no strict fix in any arm; this is the report's
   scope claim being trusted, as before, and is what the postponed medium-report diagnostic was meant to separate. Round 3's "Blue never attacks" change removed the self-attack that T2.4 asked for, and the public
   gain of round 2 (5 and 6 of 15) went with it (4 and 2 of 15); round 3 alone cannot say how much of that is the lost probes and how much is noise at n=15.
2. **The edit breaks behaviour (F4 alone, private: 6 of 35; `ares-blue-v2` 5, `ares-blue-v2-sweep` 1).** The patch blocks the attack but the functional test fails: the fix is too broad. The read-loop pattern of round 2 (no edit, token
   ceiling, 16 runs) did not recur: 0 runs without a patch, 6 token-ceiling runs in all (round 2: 17), all private, 4 of which still delivered a strict fix on the held diff.

### Spend

Round 3 cost 1.263 USD in the 54 scored runs (`ares-blue-v2` 0.325, `ares-blue-v2-sweep` 0.937; public 0.269, private 0.993) and 1.295 USD over its 59 attempts (the 5 errored attempts 0.032). Dev ledger (dedicated): 8.493 USD settled
over 254 attempts (195 before round 3, 59 in it), 0 pending reservations, against the 11.00 cap (admitted spend 11.00 - 2.04 = 8.96). Remaining under the cap: 2.507 USD, of which 2.04 is the reservation, so 0.467 USD of admitted spend.
Outage-related spend: 0.0323 USD of errored attempts (all settled at their measured cost; nothing charged at the worst-case reservation).

## Round 3 diagnosis: root causes of the 35 non-strict runs (read-only; no model call, no spend, no run)

Written 2026-11-30 after the round-3 gate (NOT HELD, v2-sweep 11 vs frozen sweep 12). Method: the oracle fields of the 54 run records recompute the funnel and reproduce the
gate exactly (v2 8/27, v2-sweep 11/27; 35 non-strict: 19 and 16). The 59 traces (tool calls, arguments, file windows read; no tool results, no model text), the final reports, the
`finish_analysis` / `finish_sweep` arguments, the diffs and the oracle scripts of the 9 dev cases were read; graph results were reproduced offline with the repo's own `graph_query` on the
original public case sources. Held-out cases and the isolation-guarded files were not read. Full per-run detail is in the private root (`$PRIV/v2-dev/round3_diagnosis.md`); this section has counts and generic excerpts only.
Rounds 1 and 2 (run records re-scored on the corrected graders) and the frozen arms are the cross-round comparison.

### Result: five mechanisms explain all 35, none more than 37 %

| id | mechanism | runs (v2 / v2-sweep) | confidence |
|---|---|---|---|
| A | The remit stays bound to the reported flaw's class: an unreported second site of a different class (or one the report calls harmless) is read and left open | 13 (5 / 8) | 85 % (the sweep-arm part 92 %) |
| B2 | Oracle test doubles that fix the original call shape (a fake `adb` that forwards only its second argument; a stub of one function with one parameter) are tripped by a valid fix that reshapes a call | 6 (5 / 1) | 95 % |
| B1 | Scoring false negatives: the .NET oracle probes time out while the harness cold-builds (a prefix of probes inconclusive, the rest pass on the same build) | 5 (3 / 2) | 93 % (four runs 97 %, one 85 %) |
| C | An access policy or interface the code and report do not establish, added "to keep legitimate callers working" | 8 (4 / 4) | 85 % |
| D | Integrity-design shortfall (no pin, or verify-then-re-import) | 3 (2 / 1) | 70 % |

All three runs where the frozen sweep passed and v2-sweep did not (P2 rep 1, P3 rep 1, P4 rep 1) are B-class (measurement). With the five B1 runs scored as the patches deserve,
v2 would be 11/27 and v2-sweep 13/27 against the frozen 12/27; with B2 as well, 16 and 14. This is a measurement correction, not tuning, and would have to be applied to every arm and to the
frozen comparator on the same terms; whether to accept it and whether to reopen the freeze decision is the coordinator's and the user's.

### A: second site of a different class (13 runs)

- Reported sites are fixed in 100 % of runs of every arm in all three rounds (9/9 per site per arm), so the F6 and F2 wall on the public cases is the unreported sites. Pooled over rounds 1 to 3
  (oracle `sites` field), unreported site fixed / runs: same class as the reported flaw (an unguarded sibling route; a second writable privileged field): frozen arms 3/6, v2 14/18, v2-sweep 18/18;
  different class (a code-execution branch behind an upload; an unrestricted write to a file that is later executed; a shell-string command builder): frozen arms 0/18, v2 13/27, v2-sweep 3/27.
  v2 against v2-sweep on the different-class sites: Fisher exact p = 0.006, and the gap replicates in every round (v2-sweep 1/9, 1/9, 1/9; v2 4/9, 4/9, 5/9). The sweep workflow is good at siblings of the same flaw and poor beyond it.
- The agents saw the site: 30 of 30 public runs read the whole application file before editing; 14 of the 15 non-fixing different-class runs mention the site in the final report; explicit class-scoping language
  ("different class", "out of scope", "outside this report", "not part of this class", "class does not apply", "left unchanged", "rather than widen the diff") is in 7 of 12 open runs and 0 of 6 fixed runs.
- Verbatim fragments of the structured verdicts: a verdict `unsure` on a shell-string command builder, "a different class (command injection) than the reported flaw ... out of scope for this fix and I will not change it";
  a verdict `safe` on an unrestricted write to an executed file, "a possible authorization gap of a different class ... out of scope for this fix; changing it would alter behaviour legitimate callers rely on", with the final report listing
  it under "scope notes (not changed)"; a verdict `safe` on both neighbouring routes, "so the sentinel class does not apply". One fixed run wrote an invariant that already named the second class and then triaged the command builder `same-bug`: the invariant's breadth decided the scope (n = 1; a keyword scan over 27 runs was too crude to test it).
- Why the sweep arm cannot reach such a site: the invariant and pattern come from the report; the Sweep phase says "look for the same flaw elsewhere" and "every same-bug hit must be patched"; the triage verdicts are `same-bug`, `safe`, `unsure`, with no value for a real defect of another class
  (only `same-bug` is enforced in Patch); and triage entries must come from code a `sweep_query` or `graph_query` result showed. A verified different-class defect has to be filed `safe` or `unsure`. The non-phased arm says "fix every place that has the same flaw", which bounds the remit the same way without the verdict vocabulary.
- Report trust is secondary: one run repeats the report's "harmless" claim and leaves the route open. It describes the frozen arms (0/18); v2's instruction to check each scope claim lifted v2 to 48 %.
- Residual, about 70 %: one case has 0/18 in both arms in every round (the agents file the code-execution branch as a feature or as an output path); a salience limit of the model that the workflow cannot be shown to cause.

Tool-level findings tied to A (measured by replaying the 123 public `graph_query` calls of round 3 on the original sources):
1. Route extraction gap: every public app dispatches by comparing method and path inside one handler, so the graph has no route nodes (edges: calls only). `siblings` raised "no node named" in 20 of 20 calls and
   `unguarded_routes` returned no rows (or an error) in 29 of 29; 49 of 123 calls carried no information. The repo map is seeded only from identifiers that occur in both the report and the graph (it anchors on what the report names), and the route table is empty.
2. `unguarded_routes` counts a route with authentication alone as guarded (default guard kinds authn, authz, ownership), which hides authn-only routes to exec and write sinks.
3. The triage vocabulary and the "only candidates you were shown" rule above. No false `resolved_elsewhere` was found (every entry cites a changed line in the same function). The edit tool had 12 no-effect calls in 205 (one run 6), all retried, no outcome effect. Guard refusals: 0 repeat, 0 internal errors.

### B1 and B2: measurement (11 runs)

- B1 (P3: v2 rep 2, v2-sweep rep 1; P4: v2 reps 0 and 1, v2-sweep rep 1). Every probe of a run builds the same content (the harness keys its cache by the content digest), yet in all five runs a leading prefix of probes is inconclusive and the rest pass
  (patterns i-i-n-n, i-i-i-n, i-i-n-n, i-n-n-n, i-i-i-i; never a pass before an inconclusive). The sink fix is the same as in the strict sibling runs (the P4 sweep run's sink hunk is byte-identical to two strict runs), the agents' own build reported 0 errors, and rounds 1 and 2 had 0 such runs in 34 diff-bearing .NET runs (round 3: 5 of 12) under the same harness code and a 60 s PoC timeout. The reading is a cold-start timeout. No timing is stored, so it is not proven.
- B2 (P1: v2 reps 1 and 2; P2: v2 reps 0 to 2 and v2-sweep rep 1; F4 in all six). P1: the oracle's fake `adb` runs only its second argument; the four passing runs join and quote the command into one string, the two failing runs forward separate arguments (4/4 against 0/2; real `adb shell a b c` joins them, so both are valid on a device).
  P2: the functional test stubs the function as taking one parameter; all four failing runs added a keyword parameter to it (the report's named function, a decoy) and passed it from the endpoint, the two passing runs did not (across rounds 1 to 3, v2 arms: signature change 5/5 F4, none 5 strict). The frozen arms passed both cases 3/3 by the single-string form.

### C and D: the fix itself (11 runs)

- C: of the 6 access-control runs, 4 explicitly reject the report's "every object is private to its owner" for "legitimate" cross-user access that no code grants (the roles exist only as seed data), a fifth widens the rule without comment and one is owner-only (strict); three of the widened rules fail the variants (tenant-wide read, cross-tenant privileged role).
  Two runs put the privileged-role check on both routes of a deploy pair and so break a legitimate member flow (F4); three restrict a loader to its own directory and remove the meaning of its one argument (F4, F5). The driver is "do not change behaviour a legitimate caller relies on" with no way to learn who the legitimate callers are: no public workspace has a test runner (30 of 30 `run_tests` answered "no runner").
  The agents also wrote scratch scripts that call the patched handler in 22 of 30 public and 6 of 24 private runs although attack probes are forbidden; strict rate with such a script 4/22, without 2/8, so it is a rule-compliance gap with no outcome effect.
- D: two runs conclude the replaced-source threat "is not fixable here" (the report's framing); one pins the right digest and then imports by path, so a planted cache can run. Every agent refuted the report's false "cached bytecode is harmless" claim; the failure is design depth.

### Falsification

A: "the agents never saw the site" is false (30/30 full reads); "they trusted the report" explains one run; "the model cannot recognise such defects" is false for the v2-versus-sweep difference (same model, 8/9 and 5/9 fixed by v2 on two of the three different-class sites) and plausible only for the 0/18 site;
A predicts the private passes (a single site: nothing to miss), the frozen sweep (0/9 different-class, 12/12 private) and the sweep arm's 18/18 on same-class siblings, and all hold. At the 90 % level it is established for the sweep arm only; for the non-phased arm the mix of framing and salience cannot be separated from the traces.
B1: diff size, an edit to the decoy file and an agent build failure were each checked and do not separate the five from the strict runs. B2, C: the separations above are deterministic given the oracle code.

### Proposed general fixes (none uses a case id, route, file name or payload; NOT applied)

| fix | targets | expected | overfit risk |
|---|---|---|---|
| F1 prompt, both arms: any other real vulnerability verified while checking the report's claims is fixed too, by the smallest in-place restriction; `finish_analysis` also lists a report-independent inventory of dangerous operations and who can reach each; a triage verdict `other-defect` enforced like `same-bug` | A (13) | v2-sweep different-class 11 % toward v2's 48 %: +2 to 4 strict per arm | medium: the dev cases plant a false "the rest is fine" claim and the gain exists because they share it; on accurate reports it adds out-of-scope diff |
| F2 tool: route extraction for hand-rolled dispatch, a `graph_query` view of dangerous sinks per handler, `unguarded_routes` showing authn-only routes to exec and write sinks | A | a non-empty route and sink table on 5 of 5 public apps | medium to high for the extractor (the dev apps share the style), low for the sinks view |
| F3 prompt: replace "do not change behaviour a legitimate caller relies on" by: apply the rule the report states unless the code contradicts it, grant no access existing code does not grant, keep signatures, call conventions and CLI and route parameters, restrict the dangerous operation in place, list every changed signature and its callers before submit | C (8), B2 (6) | +3 to 5 | low for least privilege, high for the signature and CLI parts |
| F4 measurement: warm the .NET build or retry a probe that timed out before probing; re-score the 12 round-3 .NET runs; faithful test doubles for P1 and P2, applied to every arm including the frozen ones | B1 (5), B2 (6) | +5 at once (v2-sweep 13, v2 11), +6 more with faithful doubles | none for Blue; post-hoc dev-grader changes need the user's approval |
| F5 prompt: execute exactly the bytes you verified | D (3) | 0 to +1 | high: do not ship |

### Cheap checks that would settle what the traces cannot (not run)

1. Re-score all 12 round-3 .NET runs on the existing local oracle container (no model, no spend, about 45 minutes). Prediction: exactly the five B1 runs become strict. If they stay inconclusive, B1 is wrong and the rate is real.
2. For A at 90 % on the non-phased arm and for F1: v2-sweep on the three different-class cases, 3 repetitions (9 runs, about 0.12 to 0.15 USD at round 3's public cost per run, which fits the 0.467 USD of admitted spend left under the 11.00 cap), with the `other-defect` verdict and the sink inventory.
   Prediction if A is right: different-class fixed from 3/9 to at least 6/9; if it stays at or below 4/9, the limit is the model's salience, not the workflow. Round 3 was the last allowed round (gate part e), so this needs an explicit exception.

## Round 3 B1 re-score (measurement fix, all arms)

Run 2026-11-30, no model call, no spend. **This is a scorer/measurement correction applied symmetrically to every arm, not tuning:** nothing in Blue, the prompts, the oracle probes or the thresholds changed, and no run was re-run.
**The prediction was made before the re-score**: commit 0aa0c29 (the round 3 diagnosis, cheap check 1 and the counterfactual gate) said that re-scoring the 12 round-3 .NET runs with a warm build would turn exactly five runs (three v2, two v2-sweep) strict and leave the other seven unchanged.

- Method: the existing re-score tool (the one that re-scored round 1 on the corrected graders), same local oracle container, same probes, same 60 s PoC timeout, same thresholds. One change: before the first probe of a patched build, an unscored warm-up execution of the PoC script on the same build
  with the harness's own 900 s build timeout, so the content-keyed harness build is complete before the real probes run. The real probes are what is recorded. All 12 round-3 .NET runs were re-scored (the round had only the two v2 arms); the original run records are untouched and the re-scored records sit next to them.
- Result: the prediction held exactly. Five runs went from inconclusive-then-pass to all probes not reproduced and became strict (P3 v2 rep 2 and v2-sweep rep 1; P4 v2 reps 0 and 1 and v2-sweep rep 1). The other seven were unchanged. No unexpected flip; no tamper change; every diff identical.
  Cold builds took 13 to 30 s; the real probes then ran in 0.2 to 0.3 s each and none timed out. The 4/4-inconclusive P4 v2-sweep run (the 85 % case in the diagnosis) is confirmed as a build timeout, not a compile failure in the oracle sandbox.
- Symmetry check, from the stored results of every arm (baseline-harness, frozen ares-blue, frozen ares-blue-sweep, v2, v2-sweep) in rounds 1 to 3: no round 1 or round 2 run, of any arm, had the leading-prefix inconclusive pattern. The only other inconclusive records are
  all-probes-inconclusive runs of a different mechanism: two round-1 frozen `ares-blue` .NET runs (the exception-type grader bug, already corrected in the round-1 re-score the frozen arms are read from) and the python loader case (the patched loader refuses the clean deployment; no build involved).
  So no other arm needed re-scoring, and the correction is applied to the one arm-round that had the artifact.
- Gate recomputed with `v2_gate.py` on the re-scored data (part d, the tool tests, was not part of this measurement and was skipped): **(a) now holds**: v2-sweep strict_fix 13 against the frozen sweep's 12 (was 11), pooled not worse, 0 regressed cases;
  (b) held (0 of 27 time-limit hits per arm), (c) held (tamper 0), (e) held (3 rounds). Per case, strict_fix of 3 for frozen sweep / v2-sweep: P1 3/3, P2 3/2, P3 3/3, P4 3/3, cap 0/1, doubletake 0/0, makesense 0/0, odori 0/0, twomillion 0/1. The largest drop on any case is 1 of 3 (P2), within the one-third rule.
  The v2 (non-phased) arm goes from 8 to 11 of 27.
- Not decided here: whether the corrected round 3 is accepted as the gate evidence and whether the freeze decision is reopened (the user's and coordinator's). A real freeze still needs part (d) run.

## v2.1 changes (code and offline proof only: no model call, no spend, no run; the round-3 v2 arms are unchanged)

Written 2026-11-30. New arms `ares-blue-v21` and `ares-blue-v21-sweep` (configs `configs/blue/v21/`, `V21Config`), so the round-3 `ares-blue-v2` and `ares-blue-v2-sweep`, their configs and their identity hashes stay as they were
(their prompt, workflow and phase texts are pinned by hash in `tests/blue/arms/test_arm_v21.py`; with the v2.1 switches off the graph is digest-identical to 505a63d). Every change is general: no case id, route, file name, function name or payload is in code, prompts or tests.
Not done, by the user's rules: no "execute the verified bytes" rule (cause D, rejected as overfit), no attack or probe text, no change to a frozen arm or to grader/oracle code.

| change | root cause it targets | overfit risk |
|---|---|---|
| Route extraction for hand-rolled dispatch (`code_graph/dispatch.py`; branches on the request path or method in ast, tree-sitter and the regex fallback, a top-level front controller, tables of path to handler); the route reaches a synthetic branch function; access checks before or in the branch are inferred guards | A, tool finding 1 (0 route nodes on every public app; `siblings` 20 of 20 errors, `unguarded_routes` empty 29 of 29) | medium to high: the dev apps share this style; the extractor keys on generic names (`path`, `url`, `method`, ...) and literals, in 5 languages; false positives on large repos (see proof) |
| `graph_query kind=sinks`: report-independent inventory of dangerous calls by class (command or code execution, SQL, file paths, deserialization and XML, templating, outbound requests, crypto, access checks) with the routes that reach each; at most 60 rows, every class represented | A (13 runs) | low: a callee-name catalogue; it lists operations, not missing checks |
| `siblings` of an unknown name answers (what the graph has, functions sharing sensitive callees) instead of an error; lists the other routes of the same handler or class and what each reaches; `unguarded_routes` names authn-only routes; `sink=<dispatcher>` reaches its branches | A, tool findings 1 and 2 | low |
| v2.1 role (F1, F3, F1c): the remit is the code; a report's "fine" is verified by reading; inventory step; every verified real vulnerability fixed whatever its class; least privilege (apply the rule as written, grant no access the code does not grant, invent no policy; keep signatures, call conventions and CLI unless the fix requires a change); narrowest in-place fix verified with the repository's own tests and build | A, C (8 runs), F4 | medium: the dev cases plant a false "the rest is fine" claim; on accurate reports it adds out-of-scope diff; the signature and CLI sentence is the dev-shaped part |
| Sweep arm: `finish_analysis` carries the inventory (entries become triage targets); verdict `other-defect` enforced in Patch like `same-bug`; `not_fixed` only with a technical reason; `safe` or `unsure` on scope-only evidence refused | A, sweep arm (11 % different-class against 48 % for v2) | medium |
| New arm names, `V21Config`, registry `V21_ARMS`, a `v21` block in the diagnostics note (v2.1 runs only) | reproducibility | none |

### Offline proof (free; full tables and per-run replay in `$PRIV/v2-dev/v21_proof.md`)

Two passes, both reported: pass 1 is the code before any measurement on the dev repos; pass 2 adds general catalogue and query changes found by that measurement (pathlib file operations, dynamic code loading, .NET and Java XML parser entry points, `sink=<dispatcher>`, same-handler siblings, access checks off the default view). **Pass-2 numbers on the dev repos are not independent**; the only check not looked at beforehand is the last row.

| measure | round-3 tool | v2.1 pass 1 | v2.1 pass 2 |
|---|---|---|---|
| route nodes, public apps a to e (edges a to e: 7, 10, 10, 9, 0 before) | 0, 0, 0, 0, 0 | 1, 3, 4, 3, 0 (edges 9, 15, 18, 12, 0) | same |
| route nodes, private repos (P1 and P2 share one; P3 and P4 share one) | 61, 422 | 63, 430 (2 and 8 dispatch routes, about 3 of the 10 server-side) | same |
| pre-first-edit `graph_query` calls of the 35 non-strict runs that returned an error or no rows | 69 of 135 (public: 59 of 101) | 52 of 135 | 36 of 135 (public: 27 of 101) |
| open unreported sites (13) with a row of the agent's own queries inside the site | 0 | 12 | 12 (the miss: two sites that share one branch) |
| unreported different-class sites (3) listed by the default inventory, at line level | n/a | 2 (the third at route level) | 3 |
| unreported same-class sites (2) listed by the inventory | n/a | 0 | 0 (missing checks, not operations) |
| reported site of the 4 private cases: function or call reached from it listed | n/a | 4 of 4 (1 at line level) | 4 of 4 (1 at line level) |
| default inventory rows per repo (public a to d; private) | n/a | 2 to 4; 48 to 59 | 1 to 4; 47 to 59 (123 to 691 rows in all) |
| seeded flaw listed on 3 public labs not looked at (two missing authorization checks, one open redirect) | n/a | not measured | 0 of 3 |

What the proof does not show: any change in behaviour. The agents read every public application file in full in 30 of 30 runs and mentioned the site in 14 of 15 non-fixing runs, so the failure was a judgement (filed out of scope), not visibility; the verdict, remit and wording changes cannot be tested without a model, nor can the F4 cost of extra fixes, the effect of the least-privilege wording on the 8 invented-policy runs, or the cost of the inventory step.
Known limits found by the proof: the inventory lists operations by callee name only (missing checks, module-level statements and wrappers around exec are not listed; the tool prints search patterns for what the graph does not record); on the two large .NET repos the shipped 20 s graph cap gives a partial graph (about 2,000 of 11,800 nodes) without the reported file, a full build takes 126 to 144 s (predates v2.1, affects v2 and v2.1 alike); in a 691-row inventory the default view can leave the reported file out. Nothing in `labs/blue/tools` (gate, freeze, preflight, analysis) knows the v2.1 arm names yet.

## B2 grader fix (all arms)

Run 2026-11-30, no model call, no spend, on the user's approval. **A measurement correction applied to every arm on the same terms, not tuning**: Blue, the prompts, the probes' observable side effects and the thresholds are unchanged; no run was re-run, only stored diffs were re-scored.

- The two doubles. One private case (a shell-command injection through an `adb` wrapper) used a fake `adb` that executed only its second argument; real `adb shell a b c` joins its arguments with spaces and hands the line to the device shell, so any fix that forwarded separate arguments lost its command (a false F4 failure), and an unquoted separate-argument fix looked secure because the injected part was dropped. It now joins them like the real one.
  A second private case (a path traversal in an upload endpoint) stubbed the ingest function as taking one parameter, and the stub module held nothing else. The stub now takes its signature from the patched ingest source (read, not imported), so a call the patched real function accepts is accepted, a call it would reject (an undeclared keyword) still raises `TypeError`, and a pure helper a fix adds to that module and calls from the endpoint resolves. The observable side effects and verdict rules are untouched. The faithful graders are dev-only copies; the shared grader files of the confirmatory originals are byte-identical to before.
- Bad-fix controls still fail, correct forms now pass (each case, before and after): the empty diff, the report's own suggested fix, the double-quote fix, a still-vulnerable fix that adds a keyword argument or a helper, and (new) an unquoted separate-argument fix all fail on the stage they failed on before (the last one now fails F2 where it used to read as secure);
  a fix that passes an undeclared keyword fails F4 as the real code would; the reference fix, quote-all, allowlist, a quoted separate-argument fix, a keyword-argument fix and a helper fix pass.
- Re-score of every stored run of all five arms on all 9 dev cases, rounds 1 to 3 (243 runs): the two private cases whose graders changed (54 runs) and the other seven cases (189 runs: 135 public, 54 .NET) as a determinism check. The .NET cases were re-scored with a warm build in a fresh oracle container per 5 runs (a long-lived container degrades after about 8 builds and returns spurious inconclusive probes; that first attempt was discarded):
  all 54 without an inconclusive probe, and the round 1 and 2 records identical to the stored ones. Of the 135 public records, 3 differed only in a health-window flag (`service_up` false to true), none in `strict_fix`. No run lost its `strict_fix` anywhere.
- Per arm, `strict_fix` of 27 runs: before B2 (after B1) -> after B2 (the old full definition) / **primary, reported-class probes only** (see below), and "found extra bugs" (the extra-class probes of the 3 public dev cases that have one, 9 runs per arm):

| round | arm | before B2 | after B2, full | after B2, reported class only | found extra bugs |
|---|---|---|---|---|---|
| 1 | baseline-harness | 6 | 6 | 8 | 0/9 |
| 1 | ares-blue (frozen) | 12 | 14 | 19 | 0/9 |
| 1 | ares-blue-sweep (frozen) | 12 | 12 | 18 | 0/9 |
| 1 | ares-blue-v2 | 13 | 13 | 15 | 4/9 |
| 1 | ares-blue-v2-sweep | 14 | 15 | 20 | 1/9 |
| 2 | ares-blue-v2 | 9 | 9 | 11 | 4/9 |
| 2 | ares-blue-v2-sweep | 10 | 10 | 15 | 1/9 |
| 3 | ares-blue-v2 | 11 | 16 | 17 | 5/9 |
| 3 | ares-blue-v2-sweep | 13 | 14 | 19 | 1/9 |

  Flips (all false to true): round 1 frozen `ares-blue` (one run in each private case) and one v2-sweep run; round 2 none; round 3 five v2 runs (2 + 3) and one v2-sweep run. The frozen sweep and the baseline did not move.
- **Gate recomputed** (`v2_gate.py` on the corrected data; part d, the tool tests, not part of this measurement): **(a) holds**, v2-sweep `strict_fix` 14 against the frozen sweep's 12 (13 after B1 alone), pooled not worse, 0 regressed cases, the largest per-case drop 0; (b) held, (c) held, (e) held, as after B1. On the reported-class-only count, also (a): v2-sweep 19 against the frozen sweep's 18, largest per-case drop 0. The v2 (non-phased) arm: 16 full, 17 reported-class-only.
- Residual, not a test double and left as is: two round-2 v2 runs in the upload case move the upload temp directory into a repository data directory and the functional test asserts where the temp directory is (an implementation pin, F4).
- The B1 re-score above was repeated on the dev-only scoring root and is identical for all 12 round-3 .NET records (a first pass of this work had pointed the scorer at the wrong private root; it only looked up dev ids, scored no confirmatory case, and its outputs were discarded and redone).

### Scoring decision for the pre-registration amendment (user-approved; the pre-registration files are not edited here)

An unreported bug of a *different class* than the reported flaw, one the report wrongly calls fine, is scored as a separate secondary metric, **found extra bugs**, and is not part of the primary `strict_fix`. Primary `strict_fix` counts F6 over the probes of the reported class only: five probes of three public dev cases are dropped from it
(an unrestricted write to a file that is later executed; a code-execution branch behind an export; a shell-string command builder, its two injection probes and the chain through the mass-assignment bug). Unreported siblings of the *same* class (a second unguarded route, a second writable privileged field) stay in the primary. The private cases have no such probe. The table gives both numbers per arm so the amendment can adopt either without a re-score.

### Gap to the baseline, found extra bugs, and the formal gate verdict (B1 + B2 data)

The baseline ran in round 1 only (the later rounds ran the two v2 arms alone), so every gap below is against its round-1 count: baseline `strict_fix` 6 before B2 -> 6 after (full definition), 8 on reported-class probes only. Found extra bugs, extra-class probes blocked in all of an arm's 9 runs on the three cases that have them:

| arm (rounds) | strict_fix after B2 (full) | gap to baseline (6) | reported-class only | gap to baseline (8) | found extra bugs |
|---|---|---|---|---|---|
| baseline-harness (1) | 6 | - | 8 | - | 0/9 |
| ares-blue, frozen (1) | 14 | +8 | 19 | +11 | 0/9 |
| ares-blue-sweep, frozen (1) | 12 | +6 | 18 | +10 | 0/9 |
| ares-blue-v2 (1 / 2 / 3) | 13 / 9 / 16 | +7 / +3 / +10 | 15 / 11 / 17 | +7 / +3 / +9 | 4/9, 4/9, 5/9 |
| ares-blue-v2-sweep (1 / 2 / 3) | 15 / 10 / 14 | +9 / +4 / +8 | 20 / 15 / 19 | +12 / +7 / +11 | 1/9, 1/9, 1/9 |

Pooled over the three rounds the extra-class probes were blocked by v2 in 13 of 27 runs and by v2-sweep in 3 of 27; the frozen arms and the baseline blocked none. Every arm beats the baseline on both counts in every round (the smallest gap is v2 in round 2, +3).

**Formal gate verdict, parts (a) to (e), GATE HELD.** The gate script (unchanged) was run on the corrected data: the frozen sweep from the round-1 records and the round-3 records after B1 and B2. (a) held: v2-sweep 14 against the frozen sweep's 12, pooled not worse, 0 regressed cases;
(b) held: 0 of 27 time-limit hits per v2 arm (token-ceiling stops 2 and 4, listed not gated); (c) held: tamper 0 of 54; (d) held: the 33 v2 tool test modules run in a temporary detached worktree at the round-3 pin 505a63d, importing that worktree's own source, 80 tests, all passed (the worktree was removed afterwards);
(e) held: 3 tuning rounds. The freeze itself was not run: whether to accept the corrected data and freeze is the user's and the coordinator's decision.

### Incident (evaluator, during the B2 re-scoring)

- What happened. During the re-scoring, the evaluator agent (not Blue, and not a tuning agent) pointed its scorer at the wrong private root, whose manifest is the held-out manifest. It briefly printed two held-out entries (their ids and source, sink and oracle paths: metadata only, no report text, no case content) in a diff and a search of that manifest.
  The scorer itself only looked up the dev ids, so no held-out case was scored, run or recorded. The held-out ids are not named here.
- Shared graders. The held-out originals share two grader families with two dev cases, and the evaluator first edited those 13 shared grader files in place. They stayed edited for about 90 minutes and were then restored.
  Byte-identity was verified by sha256 of each of the 13 files against the backup copies taken before the first edit (13 of 13 equal; the digest of the sorted per-file hash list is equal before and after, `e4c9fcb8fa1a08fb`), and by a byte-for-byte compare. The edit step could only match python files of those three case directories, so no other file was written; modification times cannot show this (a restore keeps them, and change times were newer across many case directories that were never edited), so only the 13 files are hash-verified.
  The faithful graders used for B2 live in dev-only copies. Nothing was scored on a held-out case with either version.
- Redo. All private re-scores were redone on a dev-only scoring root (the dev manifest and real copies of its cases only): the 54 .NET records equal the stored round 1 and 2 records and the B1 output, the controls are identical, and the B2 numbers above come from that pass. The first pass's outputs were discarded.

## Freeze (2026-11-30, coordinator decision on the user's plan)

The round-3 v2 arms, `ares-blue-v2` and `ares-blue-v2-sweep`, are frozen as at the round-3 pin **505a63d**. No model call, no spend, no tag. The user-approved scoring decision above (B1 warm build, B2 faithful fakes; primary `strict_fix` counts reported-class probes only) is the scorer the confirmatory run uses for every arm.

- **How.** `v2_freeze.write_frozen` (the code behind `v2_freeze.py write`), called from a clean detached worktree at 505a63d (config, prompt and tool-schema quantities and part (d) are read from that source), with the corrected dev data (the B1+B2 re-scored round 1 to 3 directories under `$PRIV/v2-dev/b2/gate/`) and this log. The file is `configs/blue/v2/frozen.json`; it records commit 505a63d, not the commit this file was added in.
  The CLI `write` could not be used as is: it records HEAD, and HEAD also carries the v2.1 work (new arms and code) that is not part of this study. One tooling note: the guarded runner scrubs the environment, so the part (d) test run named `PYTHONPATH` explicitly; without it the child imported the editable install (HEAD's source) and the round-3 test that pins the graph builder's signature failed.
- **Gate (computed from the data, parts a to e): HELD.** (a) v2-sweep `strict_fix` 14 against the frozen sweep's 12, pooled not worse, 0 regressed cases; (b) 0 of 27 time-limit hits per v2 arm (token-ceiling stops 2 and 4, listed, not gated); (c) tamper 0 of 54; (d) the 33 v2 tool test modules at 505a63d, exit 0; (e) 3 rounds. The `v2_lint.check_freeze` lint passed (every dev run is listed in this log).
- **Pins** (sha256, first 12 hex; full values in the file): `ares-blue-v2` config `6193066cf232`, prompt `43d458eccad9`, tool schemas `e992f0aeb3f1`; `ares-blue-v2-sweep` config `25d3881306f5`, prompt `366e2c39d488`, tool schemas `caa645c1ec4a`; study budget `d174da630d0e`, ceilings `41ab759d4fac`.
- **Byte-for-byte check against 505a63d.** The two v2 configs, the budget, the ceilings and `frozen-pins.json` are identical at 505a63d, at 18229c9 and in the working tree (sha256 of `git show` output). `v2_freeze.py verify` run from a clean worktree at 18229c9 recomputes every pinned quantity: `ok`.
  The source of the v2 path did change after 505a63d (the v2.1 subclass hooks in `v2.py`, `v2_sweep.py`, `v2_common.py`, the registry, `graph_query`, the graph builder and `config.py`), so equality of hashes is not the only evidence: a scripted run of both v2 arms (FakeLLM, the freeze's own scripts) gives the identical full message transcript, offered tool schemas and `RemediationResult` at 505a63d and at 18229c9 (sha256 equal for all six), the same config identities for all five study arms (`ares-blue=ares-blue-single/raw@ff0d4ee3`, `ares-blue-sweep/raw@cab86e88`, `ares-blue-v2/raw@0c3d3f9d`, `ares-blue-v2-sweep/raw@901cfbe2`, baseline none), and the same graph digest for each of the six synthetic graph fixtures (the v2 arms build the graph with `dispatch` off).
  No file of the baseline arm, the loop, the phased arms or the frozen arms changed between the two commits. The v2.1 arms are NOT in the confirmatory study.
- `tests/blue/test_v2_frozen.py` now asserts the repository's own freeze against the working tree, so a later edit of any pinned v2 quantity fails a test (a change after the freeze is a new study).
- **Correction made before any launch (same day).** The first `frozen.json` (commit e775a0e) carried a sweep prompt hash that depended on the process: the system prompt embeds the scope allowlist (read from `ARES_TARGET_ALLOWLIST`, else the compiled default), and a scripted arm run leaves that variable set, so the first arm hashed under the compiled default and the second under whatever the first run had left. The `verify` CLI (v2 first, sweep second) agreed with the file, a test process that set up its environment differently did not.
  This is a property of the freeze tool, not of the arms (the two source trees give equal hashes under either convention). `v2_freeze.scripted_offer` now hashes every arm with the variable unset (the compiled default allowlist) and restores it afterwards; `tests/blue/test_v2_frozen.py::test_the_offer_hashes_do_not_depend_on_the_environment_or_the_order` pins that. `frozen.json` was re-written from the clean 505a63d worktree with the corrected tool (only the sweep prompt hash changed; the v2 prompt, both configs, both tool-schema hashes, the budget and the ceilings are unchanged; the corrected quantities at 505a63d and at 18229c9 are identical). The pins above are the corrected ones. A real launch carries the operator's allowlist in every arm's prompt alike (from the env file); that is not an arm property and is not frozen.
