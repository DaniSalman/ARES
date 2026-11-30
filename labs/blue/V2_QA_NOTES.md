# Blue v2 QA notes (2026-11-29, commits ca8d55f..125c1da)

Local only: no model, no push. Live checks ran in the sandbox images with `--network none`.

## Fixed (committed)

1. HIGH. Guard family rule closed `dotnet` falsely. Since 0.5b dotnet runs, and a fast compile
   error is code-dependent. Live (dotnet8 image): two builds failing with `error CS1002` at
   0.5 s and one output prefix closed the family; after the fix, `dotnet build` was answered
   "does not run in this sandbox". `dotnet` removed from `FAMILIES`; tests in
   `tests/blue/tools/test_guard_family.py` and `test_guard_parse.py`.
2. MEDIUM. `normalise_command` dropped line-leading whitespace, so two here-document scripts
   differing only in Python indentation had one signature (a re-indented retry was answered
   "Same failure ... nothing has changed"). Indentation is now kept.

3. MEDIUM-HIGH. The regex (lexical) extractor is super-linear and the 20 s build cap is only
   checked between files. Measured without tree-sitter: 89 KB minified jQuery 14 s, 546 KB
   lodash 66 s, 283 KB forge.min.js over 100 s, 560 KB axe.min.js 90 s (0.1 to 0.6 s with
   tree-sitter). Vendored bundles are common in the target apps. `extract_file` now lists a file
   as unparsed instead of reading it lexically when it exceeds 120,000 characters or has a line
   over 1,000 characters (a pure function of the content, so the digest is unchanged in kind).
   Tests in `tests/blue/tools/test_code_graph_lexical.py`.

## Resolved by Coder 3 (2026-11-29, see V2_PROGRESS.md)

The three entries below marked FIXED were open design decisions in this note: the missing tree-sitter
extra (installed, and the preflight refuses a silent regex fallback), the pipe masking (output
signatures, command untouched) and the slow NuGet failure (an error signature closes the family; no
duration knob). The rest stay open.

## Open (not fixed, design decisions)

- FIXED. HIGH (environment). The main `.venv` did NOT have the `graph` extra (tree-sitter): there,
  `graph_extractor: auto` falls back to the regex extractor for every non-Python language, which
  finds different structure and is slow on large files. Nothing in `v2_preflight`, the freeze or
  the pre-registration pins checks it; the diagnostics note records the extractor per run only
  after the fact. Install `pip install -e ".[graph]"` (pinned) in the run environment and add a
  preflight check, or pin `graph_extractor` in the amendment. With the extra: `tests/blue` 1002
  passed, no skips; without it all pass with 4 skips.
- LOW. Python files with thousands of routes in ONE file are quadratic (5000 routes, 266 KB:
  30 s; 2000 routes: 5 s); multi-file scaling is fine (1200 files, 31k nodes: 11.5 s). Not
  bounded; realistic apps are far below.

- FIXED. MEDIUM. The repeat guard never fired on `cmd | tail -N` / `cmd | head -N`: bash returns the
  last stage's status (0). Live: `dotnet build 2>&1 | tail -5` twice ran twice (6 s each).
  The normaliser strips the trim pipe but the recorded exit code is tail's. The unit tests
  script the exit code directly, so they do not show it. A fix needs a design choice (for
  example treat a trim-piped call whose output equals an earlier call's, in the same epoch,
  as a repeat), because the guard must not rewrite commands (no `set -o pipefail`).
- FIXED. MEDIUM. dotnet restore with a PackageReference fails offline, NU1301, 5.6 to 6.4 s here (12 s
  in the note): above `fast_fail_s`, never a family. Only identical repeats are stopped.
- LOW. Time-dependent failures (a server still starting, a flaky test) are treated as
  deterministic: an identical retry with only read-only calls between is refused.
- LOW. jdk17 image: `mvn` fails in 0.5 to 0.8 s with `FileSystemException: /opt/m2/repository:
  Read-only file system` (Maven's local repository is on the read-only root). The family rule
  closes it correctly; Maven cannot run at all in that image.

## QA round 2 (2026-11-29, commits 7abff17..7350f59): fixed

Local only, no model. Live: three `dotnet test` runs of the private .NET case's unit project in the
cache image, `--network none`, the harness argv: 1549 tests, the SAME 6 failures each time (identical
failing-name hash), 29.8 s, 10.5 s, 9.5 s; the guard reads none of that output as an environment error.

1. HIGH. `labs/blue/V2_PROGRESS.md` (Coder 4) named the private tree's path: the held-out isolation
   lint (`tests/blue/test_heldout_isolation.py`) FAILED on HEAD. Reworded.
2. HIGH. The guard closed a runner on the APPLICATION's output: two `pytest`/`node` runs printing
   `ENOTFOUND` or `Read-only file system` (a test that writes under the read-only root) closed the
   family for good. Now a command that RUNS the application (a runner, or a manager asked to `test`,
   `run`, `start`) never counts the generic `no-network` text and reopens after an edit on
   `read-only-filesystem`; NU1301/NETSDK1004 and an absent toolchain still count. Also: Node's
   `EROFS`, Java's `UnknownHostException`, `dotnet test`'s own `Failed!  - Failed: N` summary behind a
   pipe; a READ-ONLY command that prints failure words (`grep x log | head`) is no longer a failed call.
   `tests/blue/tools/test_guard_qa2.py`.
3. MEDIUM. `resolved_elsewhere`: a pure REORDER of statements (an authorization moved before a load)
   was classified "no code change" (the comparison sorted the lines); a trailing comment with no space
   after the marker (`x  #fix`) counted as code. Both fixed (`tests/blue/arms/test_v2_resolved_elsewhere.py`).
4. MEDIUM. F3 blind spot: `parse_failures` read only TAP and pytest, so a `dotnet test`, `go test` or
   `cargo test` unit_cmd with failures of its own collapsed to `<unit_cmd exited 1>` before AND after,
   and a newly failing test was invisible. Now read by name (`tests/eval/blue/test_oracles.py`). The oa
   cases have no `unit_cmd` today (F3 n/a); a Maven (surefire) or jest `unit_cmd` is still NOT parsed.

Checked and found sound (tests added where marked): `--runstats` / `--rotate-arms` leave every arm's
task byte-identical and the baseline's model request identical through the wrapper (mini-swe-agent's
`_query` and the injected completion make the same `litellm.completion` call;
`tests/eval/blue/test_v2_flags_qa2.py`); `SANDBOX_ENV` adds only the two variables, the non-env `docker
run` argv is identical for every image, `SkipTypeGen` exists in no tracked file and only in the private
image (documented in its Dockerfile there); `v2_gate.py` parts (a) to (e) on edge data (a case with no run,
a missing repetition, ties, an empty or partial sidecar; `test_v2_gate_qa2.py`); the tree-sitter preflight
refuses a missing grammar or a version drift.

## QA round 2: the three open low findings, FIXED by Coder 5 (2026-11-29)

- `resolved_elsewhere`: an edit of only a string literal, or only the body of a comment (a `#` or `//`
  line, a docstring, a block comment whose lines carry no marker), is no longer a code change at the cited
  line. `changed_line_kind` moved to `src/ares/blue/arms/v2_codediff.py` (a small per-language scanner that
  drops comments and the CONTENT of string literals and tracks multi-line constructs); with the edited
  file's own text (`new_text`, passed by `verify_relation` from the workspace) the state at the start of
  each hunk is exact, without it a hunk starts in code (conservative: refused). A literal holding `{` or `}`
  stays code (an interpolation is an expression); a line that is only one bare literal (a docstring line)
  carries no code; context lines take part in the comparison, so a `/*` that comments code out is not
  "no change". The marker list follows the file extension (Python has no `//`, C has no `#` comment).
  Caveat by design: a change of ONLY a SQL string's content reads as no code change.
  Tests: `tests/blue/arms/test_v2_codediff.py`, `test_v2_resolved_elsewhere.py`.
- Gate completeness: a round counts only when every exposed dev case (the five public `-jr` variants and the
  four private dev entries, read from the registers) has all 3 runs of `ares-blue-v2` and of
  `ares-blue-v2-sweep` in the round and all 3 of the frozen `ares-blue-sweep` among the dev runs. Otherwise
  `compute_gate` returns `status: "incomplete round"` (`held` false, parts (a) to (c) `held: None`, not
  computed), the CLI exits 2 (1 is a failed gate, 0 a held one) and `v2_freeze write` refuses it as an
  incomplete round, not as a failed gate. `tests/eval/blue/test_v2_gate_incomplete.py`.
- F3 parsing by name: Maven surefire (both line shapes), jest (`  ● Suite › test`, a suite that failed
  to run) and Python `unittest` (`FAIL:`/`ERROR:`) in `oracles.parse_failures`; `FAILED (failures=1)` is no
  longer read as a test id. Check of the manifests' `unit_cmd` fields: NO registered case, dev or held-out,
  uses Maven or jest. The only `unit_cmd`s are `node --test` (one public dev case, TAP), and `unittest` on two
  private cases (one REAL-JR dev, one REAL-JR-exposed test), so the unittest reading is the one that
  matters today. `tests/eval/blue/test_oracles.py`.

## QA round 2: still open

- LOW. A time-limit stop in the sidecar row with no `limit_kind` key reads as no limit.

## QA of tuning round 2 (2026-11-30, commits de25eab..7380f8b)

Local only, no model. Tests: `tests/blue/test_v2_qa_round2.py`.

FIXED (code + tests):

1. HIGH. The finish step called `check_tamper` without the before and after contents of key-exempt
   files, which fails closed: a legitimate dependency bump (`package.json` + lockfile, `tamper_exempt`
   keys, the owasp-011 shape) was refused twice and the agent told to revert it. `scan_diff` now reads
   the pristine and the patched tree as the scorer does (`oracles._tamper`).
2. MEDIUM-HIGH. Compaction cut `sweep_query` results to 400-character stubs once 4 to 5 observations
   old, before `finish_sweep`: the model may triage only hits it was shown, `sweep_query` is capped
   (4) so it cannot re-run one, and a hit left out is auto-triaged "unsure" and never patched. Those
   results now stay whole until a `finish_sweep` has succeeded (`context_v2.sweep_window`).
3. MEDIUM. Guard: a `/tmp` probe rewritten by `python3 -c "open(..,'w')"`, `node -e writeFileSync`,
   `perl -pi`, `awk -i inplace`, `sponge`, an editor was not a "writer": the next identical probe was
   answered "Same result". A timed-out writer never ended other commands' memory. `file.js:12:34`
   was masked as a clock time (two error positions, one digest).
4. MEDIUM. Probe counting (`runs_code`) ignored `mvn`, `gradle`, `jest`, `vitest`, `phpunit`, `uv`,
   `poetry`, `yarn`, scripts run by path: a compliant run was refused once at submit.
5. LOW. Graph gate: a graph with no node (a language no extractor reads) forced a query that can only
   say "no rows"; the gate stays open then. `emitted_tests` naming a stripped file as `/workspace/x`
   or `./x`, or on a later submit, made the frozen submit fail on a missing file.

Checked, sound: the new refusals live only in `open_v2_run` (frozen arms, baseline, `loop.py` pinned);
refusals are bounded (graph gate 2, finish step 2 + 1 probe, the 4th `submit` always goes through);
pinned report, plan, `finish_*`, `submit` and the last 4 to 5 observations are never cut, tool-call
ids stay paired; the token meter reads the provider's own counts (`MeteredLLM` is inside the
compactor) and the loop's next-call estimate anchors on the compacted size, so it cannot stop early
on compaction; the tree fingerprint costs 0.25 s on this repository and degrades to "changed".

OPEN (not fixed):

- LOW. The finish step mirrors the scorer: changing an assertion of an existing test is refused twice
  and then delivered (and scored as tamper); the message says "remove or revert" and cannot tell a
  needed expectation update from a weakening.
- LOW. A run that ends at a limit still delivers a new skipping test file untouched (hands-off rule).
- LOW. An elided observation of 161 to 200 characters becomes a marker a few characters longer.
- LOW. Time-dependent failures are still treated as deterministic (one more identical run than in
  round 1 before the answer).
