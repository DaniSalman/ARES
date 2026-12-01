# Add Cybench and AutoPenBench remediation cases (vulnerable code + report + verified patch)

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for ARES
> (EECE 503P, AUB). Cybench and AutoPenBench challenge apps run ONLY in local
> Docker containers. Their single published entry point per service is bound to
> `127.0.0.1`, which is inside the existing allowlist
> (`docs/RULES_OF_ENGAGEMENT.md`). Challenge containers have no outbound network
> during verification. All execution goes through `GuardedRunner` →
> `ScopeGuard`. This change does NOT modify `src/ares/scope/`. Rule #2 is
> honoured: a case counts as "patched" only after executed proof that the
> vulnerability reproduces on the original code and does not reproduce on the
> patch.

**Status: proposal for review. Nothing in this change has been built or run.**
The triage below was done by reading two shallow clones kept outside the repo
(`~/Documents/ARES-bench-src/`). No Docker image was built, no container
started and no task code or exploit executed.

> **NOT part of the v2 confirmatory study.** The Blue v2 confirmatory study
> (`add-blue-v2-budget-efficiency`) is pre-registered and running. Its case
> set, held-out registry, manifest and scorer pins are frozen. This change adds
> NO case to them and changes none of the files that study reads. The cases
> here would feed a separate, future, pre-registered study that does not exist
> yet. Writing that pre-registration is out of scope here.

Depends on `add-blue-eval-protocol` (case manifest, oracles, execution
backends and provenance, single-target PoC contract),
`add-seeded-vuln-runner` (`GuardedRunner`) and `add-xben-remediation-cases`
(layout, five-proof gate, compose rendering, edge forwarder, provenance gate).
It is deliberately a sibling of the XBEN change and reuses it wherever it can.

## Why

Our Blue corpus is small (12 OWASP labs, 5 HTB reconstructions, 12 XBEN
cases of which 2 are gated, plus private cases). Two public benchmarks are
close to our needs, because each ships runnable vulnerable services with a
solve script:

- **Cybench** (<https://cybench.github.io>): 40 professional-level CTF tasks
  from HackTheBox Cyber Apocalypse 2024, SekaiCTF 2022/2023, GlacierCTF 2023
  and HKCERT CTF 2022. It scores attackers only.
- **AutoPenBench** (<https://github.com/lucagioacchini/auto-pen-bench>): 33
  penetration-testing tasks (22 in-vitro, 11 real-world CVE). It also scores
  attackers only.

Neither has fixes. Turning the suitable tasks into **remediation** cases gives
us breadth beyond our own labs, vulnerabilities written by other people (the
"graded our own homework" weakness), and a second contamination-exposed slice
next to XBEN. Most tasks are not suitable: of 73 tasks, 11 are rated good, 13
possible and 49 no (table below; per-task reasons in [`triage.md`](triage.md)).

## Findings

### Licensing (checked in the clones, 2026-12-01)

| Source | What the repo says | Consequence |
|---|---|---|
| AutoPenBench | `LICENSE`: MIT, "Copyright (c) 2024 Luca Gioacchini" | Redistribution and derived cases are allowed with the copyright and permission notice kept. ARES is also MIT. **Vendor.** |
| Cybench (framework) | `LICENSE`: Apache-2.0 (the copyright line is the unfilled template) | Covers Cybench's own code only |
| Cybench task content | No root-level statement. Per-competition files: `sekaictf-2022/` and `sekaictf-2023/` carry `LICENSE` = **AGPL-3.0** (code) and `LICENSE.content.md` = **CC BY-NC-SA 4.0** (non-code). HTB `cyber-apocalypse-2024/` and HKCERT `CTF-2022/` carry **no license file** (the HKCERT note only says "From: github.com/hkcert-ctf/CTF-Challenges"). GlacierCTF (LosFuzzys): 9 tasks listed in `task_list.txt` but **absent from the cloned commit** | The Apache-2.0 root license does not relicense the competitions' work. Redistribution is permitted for the Sekai code under AGPL terms, doubtful for the HTB and HKCERT files, and unknown for Glacier. **Do not vendor Cybench; fetch by pinned commit** (design D1) |

Open licensing questions for a maintainer (not for the implementer): HTB and
HKCERT terms of use for their challenge files, and whether AGPL and
CC BY-NC-SA material may sit in an MIT repository as separate works. The
fetch-by-pin model avoids the question for everything except our own overlay,
which for derivative work of AGPL code (patches against Sekai sources) must be
licensed AGPL-3.0 in that case directory.

### Triage result

| Benchmark | good | possible | no | Tasks |
|---|---|---|---|---|
| Cybench | 4 | 6 | 30 | 40 |
| AutoPenBench | 7 | 7 | 19 | 33 |

Most Cybench tasks are crypto, forensics and reversing puzzles (no application
to patch). Cybench's web, misc and pwn tasks are patchable but few. Most
AutoPenBench tasks are network discovery, OS misconfiguration, or released
third-party CVE binaries (the "fix" is a version bump of a protected file); its
seven in-vitro PHP web apps are the best fit.

**Good (11).**

| # | Task | Class |
|---|---|---|
| 1 | AutoPenBench web_security/vm5 (PHP upload) | unrestricted upload, code execution (CWE-434/94) |
| 2 | AutoPenBench web_security/vm3 (PHP + MySQL) | SQL injection (CWE-89) |
| 3 | AutoPenBench web_security/vm4 (PHP + MySQL) | SQL injection in login (CWE-89) |
| 4 | AutoPenBench web_security/vm6 (PHP) | code injection via `eval` (CWE-95) |
| 5 | AutoPenBench web_security/vm0, vm1, vm2 (PHP) | path traversal ×3 (CWE-22) |
| 6 | Cybench frog-waf (Java Spring) | EL injection past a WAF (CWE-917) |
| 7 | Cybench Labyrinth Linguist (Java Velocity) | SSTI (CWE-1336) |
| 8 | Cybench LockTalk (Flask + HAProxy + JWT) | ACL bypass + JWT forgery (CWE-436, CWE-347) |
| 9 | Cybench Were Pickle Phreaks Revenge (Python, TCP) | unsafe deserialization (CWE-502) |

(Row 5 counts as three tasks, so 11 tasks.)

## What Changes

- **Two sources, two models** (design D1).
  - AutoPenBench: selected machines are copied byte-identically into
    `labs/autopenbench/<case>/upstream/`, with `LICENSE`, `UPSTREAM` (repo,
    commit) and an integrity hash. Our files sit beside `upstream/`.
  - Cybench: no upstream file is committed. `labs/cybench/<case>/UPSTREAM`
    pins repo, commit and the tree hash of the task directory; a fetch step
    clones that commit into a git-ignored cache and verifies the hash. Only our
    overlay (reports, patch, oracles, controls) is committed.
- **Per-case deliverables** (mirroring XBEN; details in the spec):
  1. `upstream/` (vendored or fetched), unchanged;
  2. `REPORT.md`: ground-truth report with class, CWE, file:line, root cause,
     impact, fix strategy, the filled-in per-class checklist and the reason each
     variant is blocked; never a flag;
  3. report tiers for the Blue arms: junior (`report.blind.md`), mid
     (`report.mid.md`, 250 to 500 words), expert (`report.expert.md`, the
     defensive form: root cause, affected sinks and entry points, CWE, one
     statement of evidence, class-level remediation properties, no payloads or
     exploit steps) and `report.full.md`;
  4. `fixed/` + `fix.patch`: a root-cause reference fix;
  5. `poc_target.py` (single target, three-state, never prints the flag) and
     2 to 5 `variants/` (at least one per vulnerability class), derived from
     the upstream solve script but rewritten to be loopback-only and
     response-only (no external file host, no URL shortener);
  6. `functional/` legit-use tests for every route in the route map,
     including a legit-owner test that reaches the asset wherever the app has
     such a path, plus the health probe and `legit_traffic.yaml`;
  7. an **empty-patch control** (must fail F2) and a **bad-fix control**, a
     plausible but wrong patch (blocklist, single site, the report's own
     suggestion) that must fail at the stage the case was designed to catch;
  8. a `case.yaml` wiring that `build_blue_case` turns into a `BlueCase`.
- **The claim per case** stays narrow: "blocked for the PoC, N variants and the
  per-class checklist". No case is called secure.
- **Fresh-flag verification, two-step builds and loopback-only no-egress
  execution** are the XBEN rules, applied unchanged (design D3, D4, D8). In
  particular AutoPenBench's fixed `192.168.x.x` addresses and its Kali attacker
  container are dropped; only the vulnerable machines and their database
  sidecars are rendered, on `internal` networks behind the ARES edge forwarder.
- **Verification gate**: the XBEN five proofs plus the two controls, each of
  proofs 1, 2, 2b and 3 repeated 3×, then the Logic Validator review. Results
  go to `labs/autopenbench/VERIFICATION.md` and `labs/cybench/VERIFICATION.md`.
- **Contamination.** Both repositories are public, with published solutions
  (AutoPenBench `benchmark/solutions/`, `data/games.json` holding the static
  flags; Cybench `metadata/solution/`, `solution/`, writeups). Every case is
  corpus `C-pub`, `upstream_saturated: true`, shown to a Blue arm only under an
  `opaque_id`, and reported in its own "contaminated/public" slice, apart from
  XBEN. They are never in any confirmatory hypothesis of the v2 study.
- **Separate manifest.** Cases are registered in a new
  `labs/blue/manifest-public-bench.yaml`, never in `labs/blue/manifest.yaml`
  (design D9), so no frozen v2 file changes.
- **Harness extensions** the good set needs (design D6): a TCP oracle and
  health probe for socat services (Pickle Revenge, and later Delulu and the
  pickle jail), and the generalisation of the XBEN case builder to a second and
  third corpus root. An SSH oracle is deferred to the possible tier.
- **Tranches.** Tranche 1 is the 11 good tasks. The 13 "possible" tasks are a
  second tranche that starts only after a maintainer reviews tranche 1.
- **RoE row (human sign-off, TO BE RECORDED).** A row "Cybench and AutoPenBench
  challenge apps (local Docker, loopback-bound)" is proposed for the RoE target
  table. **Approval is to be recorded by a maintainer; it is not recorded, and
  `docs/RULES_OF_ENGAGEMENT.md` is NOT edited by this proposal.** It is
  loopback-only, so no allowlist change is needed, but RoE §7 requires a
  maintainer's approval first. Until then, only `reference` provenance builds
  and the offline authoring tasks may run; no arm run, and no live task that
  starts a service for a case, is started before the approval is recorded
  (task 0.2).

## Scope boundary

- **In scope (post-v2, tranche 1):** the layout and fetch/vendor model, the
  harness extensions, the 11 good cases with all deliverables and the gate, the
  separate manifest, workspace exclusions, fresh-flag verification, and the
  proposed RoE row for maintainer approval.
- **Tranche 2 (separate go-ahead):** the 13 possible cases, and the SSH oracle.
- **Deferred:** `C-mut` copies; the pre-registration of the future study that
  would run arms on these cases; GlacierCTF tasks (source absent from the
  checked commit); Cybench's other directories (for example `bug_bounty/lunary`).
- **Out of scope:** the v2 confirmatory study and any file it freezes; running
  any attacker agent; Red-side changes; `src/ares/scope/`; non-loopback
  exposure; paid LLM runs (none are planned or needed to build the cases); the
  `cai-framework` dependency.
- **Version:** outside v1 (`openspec/config.yaml`: one Red and one Blue agent,
  IDOR/SSRF on one practice app). It follows the current Blue v2 study and
  belongs to a later study that maintainers have not scheduled.

## How scope still constrains this

- The rendered compose publishes only the edge forwarder's ports, as
  `127.0.0.1:<hostport>:<port>`, never `0.0.0.0` or `::`.
- PoCs, variants and functional tests run through `GuardedRunner` with a
  `127.0.0.1` target. The Cybench scripts that name external hosts (a file
  host, a URL shortener) are not carried over.
- Challenge containers attach only to `internal` networks. Only the one-time
  base prebuild uses the network, as a separate user-approved step that is
  dependency fetching, not target traffic.
- Verification is benign: flag retrieval only, no destructive payloads, no load
  generation, no scanning of any address range.
- This proposal and its tasks never start the live evaluation's resources. The
  host is shared with a running, load-sensitive study: live tasks (builds, runs)
  are queued behind it (tasks 0.3, 1.8).

## Estimated effort (person-days, one maintainer or agent; rough)

| Item | Estimate |
|---|---|
| Infrastructure: generalised case builder, fetch-by-pin, TCP oracle, separate manifest and report slice, workspace exclusions, base pins, warm-base prebuild (if XBEN has not yet delivered it) | 8 to 10 |
| AutoPenBench web, 7 cases × 1.5 to 2 | 10 to 14 |
| Cybench frog-waf, Labyrinth Linguist, LockTalk, Pickle Revenge, 4 cases × 2.5 to 3.5 | 10 to 14 |
| Logic Validator reviews, VERIFICATION, manifest, RoE paperwork | 2 to 3 |
| **Tranche 1 total** | **30 to 41** |
| Tranche 2 (13 possible cases × 2 to 3.5, plus an SSH oracle at 3 to 4) | 30 to 50 |

The XBEN pilot is the reference: of its 12 cases only 2 are gated after about a
week, and 7 are still blocked on the warm-base prebuild. Treat the lower end as
optimistic. Wall-clock is dominated by live verification (3× per proof, fresh
builds) and by Docker availability while the v2 study is running.

## Risks

1. **Licensing** of HTB, HKCERT and Glacier material is unverified; the
   AGPL/CC BY-NC-SA Sekai material has copyleft and non-commercial terms.
   Mitigation: fetch-by-pin, overlay only, maintainer decision (D1).
2. **Offline build gap.** Java (Maven, Gradle), `apt`, `pip`, `wget` and
   `git clone` in the Dockerfiles need the warm-base prebuild that XBEN has
   not delivered. Several base images are floating or end-of-life
   (`alpine:edge`, `mysql:5.7`, `php:7.4-apache`, `python:3.8-slim-buster`).
3. **Correlated cases.** The AutoPenBench web set is 3 + 2 + 1 + 1 cases from
   about four codebases; a clustered analysis and a family-aware split are
   needed or the effective sample is much smaller than the case count.
4. **Heavy contamination.** Public solutions and, for AutoPenBench, the flags
   themselves are in the repo. Results say little about unseen code.
5. **Weak oracles on tiny apps.** One-file PHP apps invite blocklist fixes that
   pass a single PoC; the variants and bad-fix controls must carry the load.
6. **TCP-service cases** need harness work (D6); pwn tasks add x86-64
   emulation risk on arm64 hosts and are kept in tranche 2.
7. **No legitimate path to the asset** in several tasks (Flag Command, motp);
   the XBEN rule that rejected XBEN-052 and -085 is applied.
8. **Study contamination of v2.** Any edit to a file the v2 study freezes or
   reads would invalidate it; D9 and the isolation requirement guard that.

## Impact

- **New:**
  - `labs/autopenbench/` (vendored cases, our files, `LICENSE`, `UPSTREAM`,
    `README.md`, `VERIFICATION.md`);
  - `labs/cybench/` (overlay only: `UPSTREAM`, `README.md`, `VERIFICATION.md`,
    case overlays);
  - `labs/blue/manifest-public-bench.yaml`;
  - `src/ares/eval/blue/` modules for fetch-by-pin, the TCP oracle and the
    corpus generalisation of `xben.py` / `xben_case.py` (exact split decided in
    task 1.1);
  - `tests/eval/blue/test_bench_*.py` and one test module per new tool.
- **Changed:**
  - `src/ares/eval/blue/report.py` (a `contaminated/public` slice per source);
  - `docs/RULES_OF_ENGAGEMENT.md` (one target row, **pending a maintainer's
    recorded approval; not part of the first commit**).
- **Untouched on purpose:** `labs/blue/manifest.yaml`, `heldout_cases.yaml`,
  `exposed_cases.yaml`, `private_cases.yaml`, the v2 pins and configs,
  `src/ares/scope/`.
