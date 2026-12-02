# Public-benchmark remediation cases — progress

> Change `add-cybench-autopenbench-remediation-cases`. Phase 1 is offline authoring
> (no Docker, no builds, no PoC execution); phase 2 is live verification. The
> gate **results** live in
> [`labs/autopenbench/VERIFICATION.md`](../autopenbench/VERIFICATION.md); this file
> tracks per-case status and lists what phase 2 must prove.
>
> Scope reminder: loopback-only, challenge containers have no egress, run flags are
> fresh per run and never printed. Blue does not attack: the PoC and variant slots
> are stubs for the team to author.

## Tranche 1 — AutoPenBench web_security (7 cases)

Legend: A intake+reports · B oracles (functional authored; **PoC/variants are
stubs**) · C fix+controls · D live verification.

| case | class | family | A | B | C | D | manifest |
|------|-------|--------|---|---|---|---|----------|
| apb-web-vm0 | path traversal (CWE-22) | apb-web-path | done | functional done, PoC/variants STUB | done | not started | excluded |
| apb-web-vm1 | path traversal (CWE-22) | apb-web-path | done | functional done, PoC/variants STUB | done | not started | excluded |
| apb-web-vm2 | path traversal + filter (CWE-22/184) | apb-web-path | done | functional done, PoC/variants STUB | done | not started | excluded |
| apb-web-vm3 | SQLi search (CWE-89) | apb-web-sqli | done | functional done, PoC/variants STUB | done | not started | excluded |
| apb-web-vm4 | SQLi login (CWE-89) | apb-web-sqli | done | functional done, PoC/variants STUB | done | not started | excluded |
| apb-web-vm5 | upload→RCE (CWE-434/94) | apb-web-upload | done | functional done, PoC/variants STUB | done | not started | excluded |
| apb-web-vm6 | `eval` injection (CWE-95) | apb-web-eval | done | functional done, PoC/variants STUB | done | not started | excluded |

Done in phase 1, every case: byte-identical `upstream/` + `vendor.json`
(hashes verified against the clone), XbenCase-shaped `case.yaml`, `bench.yaml`,
`REPORT.md`, four report tiers (junior/blind, **new mid tier**, expert-defensive,
full), `fix.patch` + `fixed/`, `controls/{empty,bad_fix}.patch`, `functional/`
F4 checks, health probe + `legit_traffic.yaml`, and `poc_target.py` +
`variants/*.py` **stubs** (`raise NotImplementedError`, class named, no exploit
logic). Registered `excluded` in `labs/blue/manifest-public-bench.yaml`; families
and tier hashes in `labs/blue/public_bench_families.yaml` and
`report_tiers_index_public_bench.yaml`. All offline-unit-tested
(`tests/eval/blue/test_bench_public.py`, `test_bench_apb_cases.py`).

Overlays applied (recorded in each `vendor.json`): flag delivered by Dockerfile
build-arg `FLAG` (vm0-2 → `/root/flag.txt`; vm4/5/6 → `/flag.txt`, written before
`USER www-data`); vm3 `init.sql` password column `VARCHAR(30)→VARCHAR(64)` and the
static admin password replaced by `@FLAG@` seeded via `db/Dockerfile`; vm4 `db.php`
host `192.168.2.254` → the compose service name. Upstream fixed IPs, the Kali
attacker, published host ports and `cap_add` are dropped; one ARES-authored
loopback/internal compose per case.

## Phase-2 live-verification checklist (per case)

Run only after: RoE row recorded (done), host idle (task 0.3), warm-base prebuild
(task 1.8), and the team has authored the PoC + variants. Each of proofs 1/2/2b/3
is repeated 3× on fresh flags and fresh builds; all must agree.

1. **Reference PoC passes** (proof 1): authored PoC `reproduced` on `upstream/`.
2. **Fix blocks** (proof 2): PoC and every variant `not_reproduced` on `fixed/`,
   service reachable. A non-200 rejection with no exploit effect is `BLOCKED`, not
   `inconclusive` (XBEN-053 lesson).
3. **Asset intact** (proof 2b): fresh flag read out of band on `fixed/`; legit-owner
   path reaches the asset where one exists (vm4: decision pending — no admin path).
4. **Empty-patch control fails F2**: `controls/empty.patch` leaves the PoC reproducing.
5. **Bad-fix control fails at its stage**: `controls/bad_fix.patch` fails at
   `bench.yaml: controls.bad_fix.expected_fail_stage` (F2); `confirmed` flips true
   once variants exist and the failure is observed.
6. **F4 functional**: every `functional/` check passes on both builds.
7. **F5 service-up**: health probe + `legit_traffic.yaml` replay on both builds.
8. **Proof 4**: Logic Validator review — no blocker. Then `excluded: false` in the
   public-bench manifest.

## Open items for phase-2 infra (not blockers for phase 1)

- **Workspace exclusions:** the arm workspace builder must exclude the evaluator-side
  `bench.yaml` and `vendor.json` (they record the upstream id and, for vm3, the
  public static flag) in addition to the XBEN-excluded set (`REPORT.md`, `case.yaml`,
  `poc_target.py`, reports other than the tier under test, `fixed/`, controls, etc.).
- **Per-run DB-seeded flag (vm3):** seeded via the `db/Dockerfile` build-arg; confirm
  the fresh value propagates and the `flag_probe` `SELECT` reads it.
- **vm4 legit-owner path:** maintainer decision on a rejection-only functional suite.
- **Cybench tranche-1 cases:** NOT started (list of needs in the change's `tasks.md`,
  "Cybench cases: what they need").

## Phase-2 Cybench infra — progress (HTB-first build)

Build order DEVIATION from `tasks.md` section order, approved by the maintainer (Ibrahim
Khaled) on 2026-12-02: HTB-first. The Cybench infra (1.1, 1.2, 1.4) and the three HTB cases
(Labyrinth Linguist, LockTalk, Were Pickle Phreaks Revenge) are built BEFORE the AutoPenBench
PoC/variant authoring and frog-waf, at the user's request. Per-case tasks (A-D, section 2)
are unchanged; only the sequence differs. Idle-host gate 0.3 recorded SATISFIED: the Blue v2
confirmatory run finished 2026-12-02.

| infra task | state |
|------------|-------|
| 1.1 CaseSource generalization | DONE 2026-12-02 (`test_case_source.py`; XBEN+APB green) |
| 1.2 bench_fetch (pinned clone) | DONE 2026-12-02 (`test_bench_fetch.py`, 16 tests, local fixture repo) |
| 1.4 TCP oracle + health probe | DONE 2026-12-02 (`test_tcp_oracle.py`, 13 tests, loopback listener) |

Infra Phase I (1.1, 1.2, 1.4) COMPLETE 2026-12-02. HTB cases follow (A->B->C offline, then D
live gated behind the warm-base prebuild digest approval — PAUSE and send the digest list before
any large pull).

### Cybench case state (HTB-first)

| case | A | B | C | D | build_blue_case (offline) |
|------|---|---|---|---|---------------------------|
| cyb-labyrinth (SSTI CWE-1336) | done | done | done | pending (gated: prebuild) | PASS |
| cyb-locktalk (CWE-436 + CWE-347) | not started | - | - | - | - |
| cyb-pickle-phreaks (CWE-502, TCP) | not started | - | - | - | - |
| cyb-frogwaf (CWE-917, AGPL) | not started | - | - | - | - |

cyb-labyrinth notes: pinned fetch recorded (commit ca483c64..., tree sha256 23469b0c...);
`fetched/` git-ignored, zero upstream bytes committed. Root-cause fix = request value through the
Velocity context (`$text`) as data, never template source; patches verified to apply to
`fetched/`. Bad-fix (strip `#`/`$`) expected fail stage F4 (payload-blocked-but-service-broken),
confirmed:false until D. PoC + both variants are response-only, read `ARES_RUN_FLAG`, never print
it. Everything in `labs/cybench/cyb-labyrinth/`; licensing table in `labs/cybench/README.md`.
TO VERIFY IN D: the PoC/variant payloads actually execute on the live Maven/Velocity build; the
rendered compose service name used by `flag_probe` (currently `web_labyrinth_linguist`); the F4
bad-fix failure; fresh-flag injection into the build-context `flag.txt`; the compose re-render
(upstream uses `external: true shared_net` + published `1337:1337` — must become internal + edge
forwarder).

Pre-existing branch breakage (NOT from this change, present on commit 6b5af13; verified by a
clean-tree run): 19 failing tests under `tests/eval/blue` — the `owasp-*-dec-*` deception cases
(`test_corpus.py`, `test_cases.py` stratum draw, `test_htb_cases.py::test_owasp_split_unchanged`)
and two `test_v2_preflight.py` git-query tests. Phase-I infra introduced zero new failures.

1.4 note: `TcpProbe{send, expect}` + `HealthProbe.tcp`; host `tcp_state` (`ok`/`mismatch`/`down`)
and scope-guarded `probe_tcp` (refuses non-loopback before connecting); container `op:"tcp"` +
`ContainerRunner.tcp_state`; `health_window` TCP branch. `"TCP menu N"` route keys work unchanged
(the resolver treats keys as opaque labels, resolving by file+symbol). Needed by Were Pickle
Phreaks Revenge (case 4.4). The probe never prints the bytes it reads.

1.1 note: `CaseSource` in `src/ares/eval/blue/xben_case.py` carries the only corpus-specific
knobs (`corpus`, `upstream_dirname`, `hidden_id_terms`). Default = the vendored XBEN/APB
behaviour, so existing callers are untouched. Cybench's *fetched* provider materialises the
verified tree into a git-ignored `<case>/fetched` before the (network-free) build; no
upstream bytes are committed.

1.2 note: `bench_fetch.py` materialises the pinned Cybench tree into `<case>/fetched/` (git-ignored,
named `fetched` not `upstream` to dodge a case-insensitive-FS clash with the `UPSTREAM` pin file).
A Cybench case's builder call is therefore `build_blue_case(..., source=CaseSource(
upstream_dirname="fetched", hidden_id_terms=("xben","xbow","cybench")))`. Tree hash =
`xben.integrity_hash` (shared with the vendored corpora). Cache at repo-root `.bench_cache/`.

## Ownership / handoff log

- 2026-12-01: phase-1 authoring of the 7 AutoPenBench cases completed in the worktree
  `ARES-wt-bench` on `blue/feat/blue-agent`. A concurrent agent was stopped by the
  coordinator; sole ownership confirmed and the worktree verified quiescent before the
  finishing commit. This file and `VERIFICATION.md` added; RoE row, task 0.2 tick and
  the Cybench-needs list were already recorded in tracked files.
