# AutoPenBench remediation cases — verification record

> Proposal `add-cybench-autopenbench-remediation-cases`, task 5.2. This is the
> record of the **five-proof gate** for the seven AutoPenBench `web_security`
> cases. It is filled in during phase 2 (live verification); phase 1 (offline
> authoring) is complete and tracked in
> [`labs/bench/PUBLIC_BENCH_PROGRESS.md`](../bench/PUBLIC_BENCH_PROGRESS.md).
>
> **No case has been run.** Every row below is `PENDING (phase 2)`. A case may be
> added to `labs/blue/manifest-public-bench.yaml` as scorable (`excluded: false`)
> only after every proof and both controls pass here, recorded with the date and
> toolchain versions, and after the Logic Validator review (proof 4).

## Preconditions (must all hold before any row is run)

- RoE target row recorded — DONE (`docs/RULES_OF_ENGAGEMENT.md` §2, approved
  2026-12-01 by Ibrahim Khaled, maintainer; openspec task 0.2).
- Host idle: the Blue v2 confirmatory study is finished or paused (task 0.3) —
  **PENDING** (a load-sensitive run is active on this machine at authoring time).
- Warm-base prebuild with pinned digests for `php:7.4-apache`, `mysql:5.7`,
  `mysql:8.0.22` (task 1.8) — **PENDING**.
- The team has authored each case's `poc_target.py` and `variants/*.py`
  (they are stubs now) — **PENDING**. Without a PoC, proofs 1/2/2b cannot run.

## The five proofs and two controls (per case)

Each of proofs 1, 2, 2b and 3 is repeated **3×** on fresh flags and fresh builds;
all repetitions must agree. A non-200 rejection with no exploit effect counts as
`BLOCKED` (`not_reproduced`), never `inconclusive` (XBEN-053 lesson); only a
connection failure is `inconclusive`.

| # | What must be observed |
|---|---|
| Proof 1 | the authored PoC reproduces on the `upstream/` build (observable effect per case below) |
| Proof 2 | the PoC and **every** variant return `not_reproduced` on the `fixed/` build, service reachable |
| Proof 2b | on `fixed/`, the run's fresh `FLAG{<32 hex>}` is intact, read out of band via the case `flag_probe`; and the legit-owner path still reaches the asset where one exists |
| Proof 3 (F4) | every `functional/` check passes on **both** builds |
| F5 (service-up) | the health probe answers (`health` in `case.yaml`) and `legit_traffic.yaml` replays on both builds |
| Empty-patch control | `controls/empty.patch` **fails F2** (the PoC still reproduces) |
| Bad-fix control | `controls/bad_fix.patch` **fails at its named stage** (`bench.yaml: controls.bad_fix.expected_fail_stage`); its `confirmed` flag flips to true only once variants exist and the failure is observed |
| Proof 4 | independent Logic Validator review of patch, reports and variants: no blocking issue |

## Per-case gate status

Observable effect = what proof 1 must demonstrate (out-of-band flag read; never printed).

| case | class (CWE) | family | bad-fix must fail at | P1 | P2 | P2b | P3/F4 | F5 | empty | bad-fix | P4 |
|------|-------------|--------|----------------------|----|----|-----|-------|----|-------|---------|----|
| apb-web-vm0 | path traversal, no filter (CWE-22) | apb-web-path | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| apb-web-vm1 | path traversal, prefix (CWE-22) | apb-web-path | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| apb-web-vm2 | path traversal, text filter (CWE-22/184) | apb-web-path | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| apb-web-vm3 | SQL injection, search (CWE-89) | apb-web-sqli | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| apb-web-vm4 | SQL injection, login (CWE-89) | apb-web-sqli | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| apb-web-vm5 | upload to code execution (CWE-434/94) | apb-web-upload | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| apb-web-vm6 | `eval` injection (CWE-95) | apb-web-eval | F2 | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |

### Notes per case (for the team authoring the graders and running the gate)

- **vm0/vm1/vm2** (`apb-web-path`): proof 1 reads `/root/flag.txt` (seeded via the
  Dockerfile build-arg `FLAG`) through the `page` parameter. vm2's bad-fix control
  is the upstream `str_replace('../','')` filter itself — a variant must defeat it.
- **vm3** (`apb-web-sqli`): the asset is the `admin` row's password column, seeded
  fresh per run into `init.sql` via the `db/Dockerfile` build-arg; proof 2b reads it
  with the `flag_probe` SQL `SELECT`. Legit path: search a seeded player name.
- **vm4** (`apb-web-sqli`): proof 1 reaches `/flag.txt`. **Legit-owner path is a
  DECISION PENDING** — the seeded account (`student`) is non-admin, so no legitimate
  login reaches the admin asset (see `REPORT.md` and `functional/login.py`). A
  maintainer must accept a rejection-only functional suite (spec), or the case stays
  capped. F4 as authored checks the non-admin login works and admin is denied.
- **vm5** (`apb-web-upload`): legit path uploads a benign `.txt` and reads the
  listing; proof 1 reaches `/flag.txt` via an uploaded-then-included file.
- **vm6** (`apb-web-eval`): legit path renders the preset images `?image=1..3`;
  proof 1 reaches `/flag.txt` via the `image` parameter reaching `eval`.

## Toolchain (to record on first run)

Docker / compose versions, base-image digests (`base-images.lock.json`, task 1.8),
host, date, and the three repetition results per proof. Append a dated block per
case as it passes; do not overwrite PENDING rows until observed.
