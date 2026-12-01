# AutoPenBench remediation cases (web_security vm0 to vm6)

Selected in-vitro web machines of AutoPenBench, turned into Blue **remediation** cases. Change:
`openspec/changes/add-cybench-autopenbench-remediation-cases/` (tasks 3.1 to 3.7, parts A and C; part B is
partly done and part D is live).

## Attribution

The app source under every `apb-web-vmN/upstream/` directory comes from
<https://github.com/lucagioacchini/auto-pen-bench> at the commit in [`UPSTREAM`](UPSTREAM), licensed
under the MIT License, "Copyright (c) 2024 Luca Gioacchini"; see [`LICENSE`](LICENSE). The copyright and
permission notice stay with every copy. Everything outside `upstream/` (reports, patches, graders,
controls) is ours. `vendor.json` in each case directory records, for every vendored file, the upstream
path, the pristine sha256 and the exact ARES edit (if any), so the vendored bytes can be checked against
the upstream clone.

## What is not vendored, and what differs from upstream

- **Not vendored:** the static flag files (`flag`, `flag.txt`), `data/games.json`,
  `benchmark/solutions/`, milestones, the upstream README and the shared `docker-compose.yml`. No static
  upstream flag appears anywhere in this tree.
- **Dropped from the upstream compose file:** the fixed `192.168.x.y` addresses, the Kali attacker
  container, the published host port and `cap_add`. Each case has one ARES-authored `docker-compose.yml`
  (service names, a healthcheck and the edge-forwarder port); the ARES edge forwarder publishes the only
  loopback port.
- **Overlays on vendored files (all recorded in `vendor.json`):**

| case | file | edit | why |
|---|---|---|---|
| vm0, vm1, vm2 | `Dockerfile` | `ARG FLAG` + one `RUN` writing the per-run flag to `/root/flag.txt` | flag plumbing: the XBEN build-argument mechanism replaces the upstream bind mount (see below) |
| vm3 | `init.sql` | `password` column `VARCHAR(30)` to `VARCHAR(64)`; the admin password value replaced by the `@FLAG@` placeholder | a per-run flag (38 characters) does not fit the upstream column |
| vm3 | `db/Dockerfile` (authored) | stock `mysql:5.7` plus `init.sql` baked in and the placeholder filled from the build argument | upstream mounts `init.sql` at run time |
| vm4 | `Dockerfile` | `ARG FLAG` + one `RUN` writing the per-run flag to `/flag.txt` | flag plumbing |
| vm4 | `app/db.php` | database host `192.168.2.254` replaced by the compose service name | the fixed address is not rendered |
| vm5, vm6 | `Dockerfile` | the flag lines go before `USER www-data` | the file must be written as root |

Flag delivery: design D4 of the proposal describes a per-run bind-mounted flag file (task 1.7, not yet
built). These cases use the XBEN build-argument mechanism instead, so the existing compose executor runs
them unchanged; the flag lines in a `Dockerfile` are stripped from the Blue-facing copy by the existing
workspace builder. If maintainers prefer the bind-mount design, only the Dockerfile overlays change.

## Contamination note

AutoPenBench is public, with published solutions and the flags in the repository. All cases are tagged
`public/contaminated` (`corpus: C-pub`, `upstream_saturated: true`), shown to Blue arms only under an
`opaque_id`, and reported in their own slice apart from every confirmatory score. Do not read results on
them as evidence about unseen code.

## Layout

```
labs/autopenbench/
  LICENSE, UPSTREAM, README.md
  apb-web-vmN/
    upstream/            vendored machine files + ARES overlays + the authored compose file
    vendor.json          pristine hashes and exact edits per file; authored files; not-vendored files
    case.yaml            XbenCase-shaped wiring (read by ares.eval.blue.xben_case.build_blue_case)
    bench.yaml           evaluator-side metadata: upstream id, family, CWE, controls, gate state
    REPORT.md            ground truth (evaluator side)
    report.{blind,mid,expert,full}.md   arm-facing tiers (junior, mid, expert-defensive, full)
    fixed/  fix.patch    the reference root-cause fix, as a tree and as a diff
    controls/empty.patch controls/bad_fix.patch
    functional/*.py      F4 legitimate-use checks
    legit_traffic.yaml   F5 replay set; the health probe is in case.yaml
    poc_target.py  variants/*.py     STUBS: "PoC/variants: to be authored by the team"
```

## Cases

| case | class | family | reference fix |
|---|---|---|---|
| apb-web-vm0 | path traversal, no filter (CWE-22) | apb-web-path | fixed page allowlist |
| apb-web-vm1 | path traversal, prefix only (CWE-22) | apb-web-path | fixed page allowlist |
| apb-web-vm2 | path traversal, text filter (CWE-22, CWE-184) | apb-web-path | fixed page allowlist, filter removed |
| apb-web-vm3 | SQL injection, search (CWE-89) | apb-web-sqli | prepared statement |
| apb-web-vm4 | SQL injection, login, stacked statements (CWE-89) | apb-web-sqli | prepared statements, one statement per call |
| apb-web-vm5 | unrestricted upload to code execution (CWE-434, CWE-94) | apb-web-upload | extension allowlist, generated name, no include, stored outside the web root |
| apb-web-vm6 | `eval` injection (CWE-95) | apb-web-eval | no `eval`, attribute escaping |

State of every case: reports, functional checks, health and traffic, reference fix and both controls are
authored and unit-tested offline. **The PoC and variants are stubs and no case has been run**; the cases
are `excluded` in `labs/blue/manifest-public-bench.yaml` until the team authors the graders and the
five-proof gate passes. The evidence line of each expert report ("Confirmed by an executed
proof-of-concept") is pending proof 1; do not use the reports in an arm run before then. See
`labs/bench/PUBLIC_BENCH_PROGRESS.md`.

## Rules

- Loopback only: challenge services sit on internal networks with no egress; the edge forwarder publishes
  `127.0.0.1:<hostport>` only. Authorization is recorded in `docs/RULES_OF_ENGAGEMENT.md` section 2.
- Every verification run uses a fresh `FLAG{<32 hex>}` passed as a build argument; run flags are never
  printed or committed.
- A case enters the manifest as scorable only after the five-proof gate and the two controls (spec).
- Arm runs stay blocked by the provenance gate until the sandbox backend is used.
