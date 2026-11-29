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

## QA round 2: open (not fixed)

- LOW. `resolved_elsewhere`: a string-literal-only edit, and an edit inside a docstring or a multi-line
  comment body (lines without a comment marker), count as code.
- LOW. The gate does not check that a round covers nine cases or that `ares-blue-v2` has all its runs
  (only `ares-blue-v2-sweep` must match the reference's cases, 3 repetitions each); the dev launch lint
  chooses the cases.
- LOW. A time-limit stop in the sidecar row with no `limit_kind` key reads as no limit.
