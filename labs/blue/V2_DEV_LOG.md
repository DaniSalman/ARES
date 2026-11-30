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

- **Dev cap: 6.00 USD (spec) -> 7.50 USD -> 8.50 USD (two user decisions on 2026-11-30, recorded here; the last one governs).**
  The user first raised `ARES_MAX_SPEND_USD` in `.env` to 7.50 for the dev phase (round 2 started under it), then to 8.50, enough
  for round 2 and the whole medium-report diagnostic (relayed by the coordinator; the value in `.env` was read back as 8.50). The
  launcher reads that one variable from `.env` at each invocation and passes it as `--max-spend-usd`, so an invocation already
  running keeps the cap it started with (round-2 public ran under 7.50) and every later one uses 8.50. The per-attempt reservation
  is unchanged at 2.04 USD (1,700,000 tokens at the dearer pinned rate), so an attempt is admitted while settled spend is at most
  6.46 USD, i.e. the admitted spend is 8.50 - 2.04. The dedicated dev ledger held 3.121 USD settled over 140 attempts before round 2
  (round 1 and the smoke), leaving 3.339 USD of admitted spend for round 2 and the diagnostic together. The spec text, design 11 and
  `configs/blue/v2-study/budget.yaml` still say 6.00 for the dev cap and were NOT edited (the per-run ceilings and the token ceiling
  are unchanged); this entry is the amendment of record. The confirmatory cap (9.00) is not changed here.
- **Round 2 pin and invocation.** Commit `1ecc00fd1753ed7f832b876741d51330708ac5af` (the HEAD of `blue/feat/blue-agent`, which holds the
  round-2 tuning changes T2.1 to T2.5, the QA fixes and the dev-grader corrections), a detached, clean worktree (`git status
  --porcelain` empty; the launcher refuses otherwise and also refuses a worktree not at the pinned sha). Exact shape, as round 1 with
  the two v2 arms: `PYTHONPATH=src <main tree>/.venv/bin/python -m ares.cli --env-file <main tree>/.env eval blue --split dev --arms
  ares-blue-v2,ares-blue-v2-sweep --budget configs/blue/v2-study/budget.yaml --runstats configs/blue/v2-study/ceilings.yaml
  --rotate-arms --blue-config configs/blue/v2/ --max-spend-usd <the .env cap: 7.50, then 8.50> --spend-ledger <dedicated dev ledger> --cases ... --repetitions 3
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
