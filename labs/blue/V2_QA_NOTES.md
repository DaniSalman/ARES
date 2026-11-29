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
