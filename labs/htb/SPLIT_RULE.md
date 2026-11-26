# HTB-reconstruction cases: pre-specified dev/test split rule

Committed before the draw and before any arm run on these cases
(add-blue-eval-protocol task 4.4, spec "Development and held-out test split").
The OWASP split (labs/blue/manifest.yaml header) is unchanged.

**Case set (fixed before the draw).** One case per audited exercise lab in
`exercises/blue-team-labs/blue-team-labs-audited/`, id `htb-<lab>`:
`htb-cap`, `htb-doubletake`, `htb-makesense`, `htb-odori`, `htb-twomillion`.
`hardening/` is excluded (configuration audits, not code patches). `garfield` is
excluded before the draw as unsound for a remediation case: its reference fix
removes the script-publishing feature outright (no legitimate path is left for a
functional test of that route), and its replication fix is policy data (a
protected-group deny list and a membership graph the vulnerable app does not have),
so a root-cause code fix cannot be told apart from a configuration change.

**Corpus.** `SOURCE_PROVENANCE.json` lists only the user-supplied writeup PDFs; it
does not mark the reconstructed code public, and the README states it is not
recovered original source. So every case is `C-priv`, with the contamination note
`pattern_public: true` (the vulnerability patterns are described in public HTB
writeups) and `exposure_tier: unseen`.

**Rule.** Per corpus stratum (here only `C-priv`, n = 5): k = round(n / 3) = 2
cases go to `dev`, drawn as

    random.Random(20261126).sample(sorted(case_ids), k)

and every other case goes to `test`. The draw is recomputed by
`tests/eval/blue/test_htb_cases.py`. The rule SHALL NOT change after the first
arm run on an HTB case.

**Amendment (2026-11-26, before any arm run on an HTB case; supersedes the draw
above).** The champion (`ares-blue-single`) was chosen and frozen on the four
OWASP dev cases. Nothing was tuned on HTB cases, so all five are untouched held-out
cases. Every HTB case is therefore `test`. The seeded draw above is kept for the
record, and its output (`htb-odori` and `htb-twomillion` to `dev`) is not used.
See `docs/EVALUATION.md` §7.4.
