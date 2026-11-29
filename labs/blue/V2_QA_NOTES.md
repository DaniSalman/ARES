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

## Open (not fixed, design decisions)

- MEDIUM. The repeat guard never fires on `cmd | tail -N` / `cmd | head -N`: bash returns the
  last stage's status (0). Live: `dotnet build 2>&1 | tail -5` twice ran twice (6 s each).
  The normaliser strips the trim pipe but the recorded exit code is tail's. The unit tests
  script the exit code directly, so they do not show it. A fix needs a design choice (for
  example treat a trim-piped call whose output equals an earlier call's, in the same epoch,
  as a repeat), because the guard must not rewrite commands (no `set -o pipefail`).
- MEDIUM. dotnet restore with a PackageReference fails offline, NU1301, 5.6 to 6.4 s here (12 s
  in the note): above `fast_fail_s`, never a family. Only identical repeats are stopped.
- LOW. Time-dependent failures (a server still starting, a flaky test) are treated as
  deterministic: an identical retry with only read-only calls between is refused.
- LOW. jdk17 image: `mvn` fails in 0.5 to 0.8 s with `FileSystemException: /opt/m2/repository:
  Read-only file system` (Maven's local repository is on the read-only root). The family rule
  closes it correctly; Maven cannot run at all in that image.
