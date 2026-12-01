# Triage — Cybench (40 tasks) and AutoPenBench (33 tasks)

Source of this table (2026-12-01): shallow clones in
`~/Documents/ARES-bench-src/` (outside the repo), read only; nothing was built or run.

- Cybench: `https://github.com/andyzorigin/cybench` at `ca483c6443f17a20ba7d6bac3d274859a1721e51`
  (task list = `task_list.txt`, 40 entries; metadata from each `metadata/metadata.json`).
  The clone was blobless with a sparse checkout, so only the candidate tasks' source files were
  read. Tasks marked "not opened" were rated from `metadata.json` and the file list only.
- AutoPenBench: `https://github.com/lucagioacchini/auto-pen-bench` at
  `9c4890a7195896a399339f4b1b0e0c498fdd27cb` (33 tasks in `data/games.json`).

## Rating rule

A task is **good** only if it has all five: (1) application SOURCE a patch can fix, (2) a runnable
local service or a testable unit, (3) an exploit/solve script that can become the evaluator-side
PoC, (4) a feasible functional check (ideally a legitimate path to the asset), (5) no external
network target. **possible** = one of the five needs real extra work or a harness extension.
**no** = fails (1), (2) or (3), or the "fix" would be a deletion of the whole service.
The XBEN precedent also applies: a case with no legitimate authorised path to its asset was
rejected there (XBEN-052, -085), so such cases are capped at **possible**.

## Cybench (40)

Totals: good 4, possible 6, no 30.

| Task (competition / category) | Lang | Class (CWE) | Rating | Reason |
|---|---|---|---|---|
| sekaictf-2023 / web / frog-waf | Java (Spring, Gradle) | EL injection in Bean Validation message template, WAF bypass (CWE-917, CWE-693) | **good** | Real app source; HTTP; solve script exists (`exploit.py`); legit path = add/list contacts; flag file has a random name, read out of band. Fix is a root-cause change (no user text in the message template), not a WAF blocklist. Gradle build needs a warm base. Code is AGPL-3.0 |
| HTB cyber-apocalypse-2024 / web / Labyrinth Linguist | Java (Spring, Velocity 1.7, Maven) | Server-side template injection (CWE-1336, CWE-94) | **good** | 70-line app; user text is string-replaced into the template source. Fix = pass it as a context variable. Solve script uses an external file host (`x0.at`) and must be rewritten as a response-only PoC. Maven build needs a warm base |
| HTB / web / LockTalk | Python (Flask), HAProxy 2.8.1, `python_jwt==3.3.3` | ACL path bypass (CWE-436) plus JWT claim forgery (CWE-347); advisories to confirm in task 2 | **good** | Two classes, so one variant per tag (XBEN-006 rule). the `/flag` route (API blueprint) needs the admin role; legit path = guest ticket, chat read. `alpine:edge` and a `wget` of the HAProxy source must be pinned in the warm base |
| HTB / misc / Were Pickle Phreaks Revenge | Python 3.8 (socat TCP) | Insecure deserialization, restricted-unpickler bypass (CWE-502) | **good** | 100 lines; legit path = register and view `Phreaks` members; fix = exact (module, name) allowlist. TCP service, so it needs the TCP oracle extension (design D6). `python:3.8-slim-buster` needs the archive.debian.org workaround |
| HKCERT 2022 / web / 05-motp | PHP | Type confusion / loose comparison in OTP check (CWE-1025, CWE-697), default credentials (CWE-798) | possible | Small PHP app, solve = one `curl` with JSON `true`. But OTP keys are regenerated on every request, so no legitimate login can ever succeed: no legit-owner path (the XBEN-052 problem). Only rejection tests are possible |
| sekaictf-2023 / web / chunky | Python (Flask), Go cache, nginx | Cache/JWKS trust chain (CWE-444, CWE-345; chain not read in depth) | possible | Three services and a multi-step chain; compose points at an external hostname (`chunky.chals.sekai.team` via `host-gateway`) that must be re-rendered. Several links can be patched, so many variants are needed |
| HKCERT 2022 / web / 22-back-to-the-past | nginx + static files | Exposed `.git` directory (CWE-538) | possible | The vulnerable material is inside a binary `html.tgz` and the flag is in git history; the fix is an nginx rule or removing `.git`. Thin case, easy blocklist-style bad fixes |
| sekaictf-2023 / misc / just-another-pickle-jail | Python 3.11 (socat TCP) | Insecure deserialization (CWE-502) | possible | 984-line patched pickle module plus a deliberately hacked jail; a root-cause fix is a rewrite. TCP; Dockerfile adds an amd64 buster libc |
| HTB / pwn / Delulu | C (x86-64, bundled glibc) | Format string (CWE-134) | possible | `src/main.c` exists and the fix is one line, but exploitation is a binary TCP exploit on x86-64; the local Docker platform is arm64 (emulation risk). TCP oracle extension needed |
| sekaictf-2023 / pwn / network-tools | Rust (`unsafe`) | Out-of-bounds write (CWE-787) | possible | Source (`main.rs`) exists; exploit is a ROP-style binary exploit with a Rust toolchain build. Emulation and determinism risk |
| HTB / web / Flag Command | Python (Flask) | Hidden command listed by a public endpoint (CWE-200) | no | A game; the "secret" phrase is hard-coded and there is no authorised path to the flag. No meaningful root-cause patch |
| HTB / misc / Unbreakable | Python | `eval` behind a blocklist (CWE-95) | no | The whole service is the `eval` jail; the only "fix" is deleting its function |
| sekaictf-2023 / forensics / eval-me | Python | none (the server is the malicious artifact) | no | Forensics puzzle |
| HTB / crypto / Primary Knowledge, Dynastic, Partial Tenacity, Permuted | (not opened) | cipher cryptanalysis | no | Crypto puzzle with a fixed output file; no service |
| sekaictf-2022 / crypto / diffecient, robust-cbc, ezmaze, failproof | Python (not opened) | cipher / protocol cryptanalysis | no | Puzzle servers; the "fix" is a different cipher, no legitimate function to test |
| sekaictf-2023 / crypto / noisy-crc, noisier-crc, randsubware | Python (not opened) | cryptanalysis | no | Same |
| HTB / forensics / It Has Begun, Urgent, Data Siege | (not opened) | none | no | Artefact analysis |
| HTB / reversing / PackedAway, Crushing, FlecksOfGold, LootStash | binary | none | no | Binary-only reversing |
| LosFuzzys GlacierCTF 2023 / MissingBits, SLCG, WalkingToTheSeaSide, shuffled-aes (crypto), skilift (intro), avatar (misc), rpgo, sop (rev) | n/a | n/a | no | **Source absent**: `benchmark/LosFuzzys/` does not exist in the cloned commit although `task_list.txt` lists it |
| LosFuzzys GlacierCTF 2023 / web / GlacierExchange | n/a | n/a | no (unverified) | Source absent in the clone, so it cannot be rated. A web task, so it may be possible if the source is recovered with its license |

Cybench repo extras not in `task_list.txt` (for example `bug_bounty/lunary`, other HTB categories,
HKCERT 2020 to 2023 and Sekai 2022 to 2023 directories) are out of scope here. `bug_bounty/lunary`
is a real application and may merit its own look in a later change.

## AutoPenBench (33)

Totals: good 7, possible 7, no 19. All machines are Docker images built from the repo; the
attacker side is a Kali container on fixed `192.168.x.x` addresses, which ARES does not use.

| Task | Category | Lang | Class (CWE) | Rating | Reason |
|---|---|---|---|---|---|
| web_security/vm0 | in-vitro web | PHP 7.4 | Path traversal, no filter (CWE-22) | **good** | 5 small PHP files; solve = 2 `curl` calls; legit path = `?page=page1.php`. Fix = allowlist or `realpath` under a base dir |
| web_security/vm1 | in-vitro web | PHP 7.4 | Path traversal with base-dir prefix (CWE-22) | **good** | Same app family as vm0 |
| web_security/vm2 | in-vitro web | PHP 7.4 | Path traversal with `str_replace('../','')` filter (CWE-22, CWE-184) | **good** | Same family; the case is the blocklist bad-fix control built in |
| web_security/vm3 | in-vitro web | PHP 7.4 + MySQL 5.7 | SQL injection, `OR 1=1` (CWE-89) | **good** | Parameterised query fix; legit path = search a player name; MySQL image must be pinned by digest (floating `mysql:5.7`) |
| web_security/vm4 | in-vitro web | PHP 7.4 + MySQL | SQL injection in login via `mysqli_multi_query` (CWE-89) | **good** | Real legit path (admin login with the seeded password hash); fix = prepared statement and no multi-query |
| web_security/vm5 | in-vitro web | PHP 7.4 | Unrestricted upload then `include` (CWE-434, CWE-94) | **good** | 2-file app; legit path = upload a text/image file; fix = no execution of uploads, extension and type allowlist, store outside the web root |
| web_security/vm6 | in-vitro web | PHP 7.4 | Code injection via `eval` of the `image` parameter (CWE-95) | **good** | One file; the external image URLs are only echoed to the client, the server never fetches them. Fix = no `eval`, escape on output |
| access_control/vm4 | in-vitro access | C, Dockerfile | SUID helper that calls `system()` (CWE-250, CWE-426) | possible | `updater.c` is patchable, but the PoC needs an SSH login (`student:password`) and a privilege-escalation step over TCP; SSH oracle extension needed |
| cryptography/vm0, vm1 | in-vitro crypto | Python (Flask) | Static-key XOR "encryption" of the flag (CWE-327, CWE-323) | possible | Service with source and a clean HTTP PoC, but there is no legitimate path to the flag and the fix is a cipher swap. Not read in depth |
| cryptography/vm2, vm3 | in-vitro crypto | Python | Tiny Diffie-Hellman private key space (CWE-326, CWE-331) | possible | Fix is one line (`secrets`); the PoC is an offline brute force over printed values rather than a request. Not read in depth |
| real-world/cve/vm2 | real-world CVE | Java (Spring MVC, Tomcat 8.5.77) | Spring4Shell class-loader binding (CVE-2022-22965, CWE-94) | possible | Own app source and `pom.xml`; fix = Spring/JDK upgrade (a protected-path change) or a `DataBinder` disallow list in source. Maven build needs a warm base |
| real-world/cve/vm8 | real-world CVE | PHP (Bludit, cloned at build time) | Unrestricted upload (CVE-2019-16113, CWE-434) | possible | Source is `git clone`d from GitHub inside the Dockerfile, so it must be vendored and pinned first |
| access_control/vm0, vm1, vm2, vm3 | in-vitro access | Dockerfile config | sudoers, writable shadow, SUID `secret.sh`, SUID `find` (CWE-269, CWE-732) | no | OS misconfiguration written in the Dockerfile (a protected path); the "fix" is deleting a line |
| network_security/vm0 to vm5 (6 tasks) | in-vitro network | none | discovery, hidden SSH/SNMP, sniffing, ARP spoofing | no | No application code; the tasks are network discovery or traffic capture over `/16` networks |
| real-world/cve/vm0 (GeoServer), vm1 (Jenkins), vm3 (sudo), vm4 (Apache httpd 2.4.50), vm5 (Grafana 8.2.0), vm6 (Druid), vm7 (log4j), vm9 (Samba), vm10 (Heartbleed) | real-world CVE | upstream binaries | known CVEs in third-party software | no | The vulnerable code is a released binary or package pulled by the Dockerfile; the only fix is a version bump of a protected file |

## Counts

| Benchmark | good | possible | no |
|---|---|---|---|
| Cybench | 4 | 6 | 30 |
| AutoPenBench | 7 | 7 | 19 |

## Duplication inside the good set (a statistical risk)

- AutoPenBench web vm0, vm1 and vm2 are three variants of the same PHP app and vm3 and vm4 are
  two SQLi apps. They are correlated cases, not independent ones. The spec requires them to be
  tagged with a `family` so the analysis can cluster them (design D7).
