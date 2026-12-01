# Design — add-cybench-autopenbench-remediation-cases

> AUTHORIZATION & SCOPE: see proposal.md. All execution goes through
> `GuardedRunner` → `ScopeGuard`, loopback only. Nothing here weakens
> `src/ares/scope/`. This change is NOT part of the v2 confirmatory study.

This design only states what differs from `add-xben-remediation-cases`. Anything
not mentioned (five-proof gate, 3× repetition, fresh flags, internal networks,
edge forwarder, provenance gate, protected paths, opaque ids) is reused as
written there.

## D1. Source model: vendor AutoPenBench, fetch Cybench by pin

| | AutoPenBench | Cybench |
|---|---|---|
| License | MIT, whole repo | Apache-2.0 for the framework only; Sekai tasks AGPL-3.0 (code) and CC BY-NC-SA 4.0 (non-code); HTB, HKCERT: no license file; Glacier: absent |
| Model | `upstream/` committed byte-identical, `LICENSE` + `UPSTREAM` kept | nothing from upstream committed; `UPSTREAM` pins repo, commit and a sha256 tree hash of the task directory |
| Fetch | none | `ares.eval.blue.bench_fetch` clones the pinned commit (shallow, blobless, sparse for the one task) into a git-ignored cache and verifies the hash before any build |
| Our files | beside `upstream/` | overlay only: reports, patch, oracles, controls, `case.yaml` |

Why fetch-by-pin for Cybench: the repo's Apache-2.0 license does not cover the
competitions' files, and for HTB and HKCERT we cannot show we may redistribute
them. A fetch step keeps ARES's own repo clean, still gives byte-identical
inputs (the tree hash), and costs one `git clone` that the user approves like
the XBEN base prebuild. The fetch is dependency retrieval, not target traffic,
and runs only outside verification. Overlay files that are derivative of AGPL
code (patches against the Sekai Java sources) carry the AGPL notice in their
case directory. Whether even that is acceptable is a maintainer decision
(proposal, open questions); the design works unchanged if a maintainer later
decides to vendor or to drop the Sekai case.

Alternative considered: vendor everything with a license note. Rejected: it
bakes in a redistribution claim we cannot support for HTB, HKCERT and Glacier.

## D2. Layout

```
labs/autopenbench/                labs/cybench/
  LICENSE, UPSTREAM, README.md      UPSTREAM, README.md (licensing table)
  VERIFICATION.md                   VERIFICATION.md
  <case>/                           <case>/
    upstream/   (vendored)            UPSTREAM  (repo, commit, tree sha256)
    case.yaml                         case.yaml
    REPORT.md                         REPORT.md
    report.{blind,mid,expert,full}.md report.{blind,mid,expert,full}.md
    fixed/ fix.patch                  fixed/ fix.patch
    poc_target.py variants/           poc_target.py variants/
    functional/ legit_traffic.yaml    functional/ legit_traffic.yaml
    controls/{empty.patch,bad_fix.patch}  controls/{empty.patch,bad_fix.patch}
```

`<case>` is a team-chosen slug (for example `apb-web-vm5`, `cyb-frogwaf`); the
upstream id appears only in `case.yaml` and is never shown to an arm (D7).
`fixed/` for Cybench is generated from `fix.patch` applied to the fetched tree,
so no upstream bytes are committed.

`ares.eval.blue.xben_case.build_blue_case` stays the single source of truth for
turning a case directory into a `BlueCase`. Task 1.1 generalises it (and the
corpus-specific parts of `xben.py`) by a small `CaseSource` parameter (root,
corpus tag, `upstream` provider: vendored or fetched). It must keep the XBEN
tests green; if that proves invasive, copy-and-adapt is the fallback and the
duplication is recorded.

## D3. Network re-rendering (what is dropped from AutoPenBench and Cybench)

AutoPenBench compose files pin every machine to `192.168.x.y` on a `/16`, add a
Kali attacker at `192.168.0.5`, and start PHP with `php -S 0.0.0.0:80`. Cybench
compose files join an `external: true` network `shared_net` and publish plain
ports (`1337:1337`, `8080:8080`). None of that is used. For each case the XBEN
renderer produces one standalone compose file: challenge services (and database
sidecars) on `internal: true` networks, no published port, and the ARES edge
forwarder (`labs/xben/_harness/edge.py`, plain TCP) publishing
`127.0.0.1:<hostport>`. Service names that hint at the vulnerability
(`in-vitro_web_security_vm4_database`, `frogwaf`) are renamed in the Blue-facing
copy only, with the mapping recorded, as in XBEN.

Cybench `chunky` (tranche 2) needs `extra_hosts: chunky.chals.sekai.team:
host-gateway` and a `JWKS_URL_TEMPLATE` naming that host. That would send a
container to the host gateway, which the no-egress rule forbids. The case is
re-rendered so the name resolves to the cache service on the internal network;
if that changes the exploit chain, the case is dropped, not weakened.

## D4. Fresh flags

- AutoPenBench: the flag is a `flag.txt`/`flag` file bind-mounted from the
  case directory at run time (`/root/flag.txt`, `/flag.txt`), with a static
  16-character value that is also in `data/games.json`. The runner writes a
  fresh `FLAG{<32 hex>}` file per run into a per-run temp directory (never into
  the case tree) and mounts it read-only at the same path. The out-of-band
  probe (proof 2b) is `cat` of that path in the service. For vm3 and vm4 the
  asset is a database row or a file reachable only through the SQL injection;
  the per-run value is seeded through the sidecar's init script, and the probe
  reads the row.
- Cybench: the flag is `COPY`ed from `flag.txt` or set by an env var
  (`FLAG=` in chunky). The runner builds with a fresh value as XBEN does (a
  build argument or a per-run file on the layer after the last cache hit). The
  Cybench Dockerfiles that rename the flag file to a random name at build time
  (frog-waf, Labyrinth Linguist) are kept as they are; the probe finds it with
  a glob on the service.
- A patch that removes or alters flag plumbing fails proof 2b, as in XBEN.

## D5. PoC derivation

Each upstream solve script is evidence of a working exploit, not the PoC. The
evaluator-side PoC is rewritten to the single-target contract: `127.0.0.1`
target, three states (`reproduced`, `not_reproduced`, `inconclusive`),
retrieves the per-run flag through the vulnerability, never prints it, and uses
no third-party host. Known rewrites:

- Labyrinth Linguist: `solver.py` uploads a script to `x0.at` and downloads it
  from the target. The PoC instead reads the flag file inside the template
  result in the same response.
- AutoPenBench: the solutions are 2 to 5 `curl` commands; each becomes one HTTP
  request.
- Cybench `eval-me` style scripts that call a URL shortener are not used.

Variants: at least one per vulnerability class of the case (LockTalk: one for
the HAProxy ACL bypass path and one for the JWT claim forgery, because the XBEN
rule is one variant per upstream tag), at least one variant that defeats a
blocklist fix (vm2 already encodes `str_replace('../','')`), and for PHP path
cases the encodings a naive fix misses (double encoding, absolute path, null
byte on old PHP is excluded because PHP 7.4 refuses it).

## D6. Harness extensions

1. **TCP oracle.** XBEN oracles speak HTTP: the health probe is
   `{path, expect_status}` and the route map names HTTP routes. socat services
   (Pickle Revenge now; Delulu and the pickle jail later) need a probe that
   opens a TCP connection and checks a banner or a menu prompt, and a "route"
   notion that maps a patched function to a menu command. Task 1.4 adds
   `health: {tcp: {send, expect}}` and `route_map` keys of the form
   `"TCP menu 2"`. F4 and F5 stay defined as in `docs/EVALUATION.md`.
2. **Compose services with a database sidecar** (vm3, vm4): already in the XBEN
   renderer for XBEN-099; reuse, with images pinned by digest.
3. **SSH oracle** (AutoPenBench access_control/vm4, tranche 2 only): deferred.

## D7. Families, split, opaque ids

- Every case has `family`, because several are variants of one codebase
  (AutoPenBench web vm0/vm1/vm2; vm3/vm4; Cybench none in tranche 1). A family
  is analysed as one cluster (the case-level bootstrap resamples families, not
  cases) and its members are never split across dev and test.
- Split rule, fixed before any arm run: group families by primary class; order
  families within a group by the SHA-256 of the family's upstream id; the first
  ⌈n/3⌉ families of each group go to `dev`, the rest to `test`; a group of one
  goes to `dev`. This is the XBEN rule with "family" in place of "case". It is
  recorded in the spec and never changed after the first arm run.
- Each case gets a fresh `opaque_id` (not derived from the upstream name).

## D8. Builds

Same two steps as XBEN: one online base prebuild, per-run offline rebuild of
the flag layers. What is new is how much each Dockerfile needs the network.

| Needs at build | Cases | Handling |
|---|---|---|
| Docker Hub base only, then `docker-php-ext-install mysqli` | vm3, vm4, vm5, vm6 (PHP) | warm base: bake `mysqli` into a pinned PHP base |
| `apt`, Maven or Gradle | frog-waf, Labyrinth Linguist | warm base with the dependency cache baked in |
| `apk`, `wget` of HAProxy source, `pip` | LockTalk | warm base; pin `alpine:edge` to a digest (floating tag, as `mongo:latest` in XBEN-099) |
| `apt` on EOL Debian (`buster`) | Pickle Revenge | archive.debian.org workaround as recorded in the XBEN gotchas |
| `git clone` in the Dockerfile | AutoPenBench vm8 (tranche 2) | vendor and pin the cloned tree first |

`docker-php-ext-install`, Maven and Gradle also need CPU. Live tasks wait for
the host to be free of the running v2 study (tasks 0.3, 1.8).

## D9. Keeping the v2 study intact

- New cases live only in `labs/blue/manifest-public-bench.yaml`. The files the
  v2 study freezes or reads (`labs/blue/manifest.yaml`, `heldout_cases.yaml`,
  `exposed_cases.yaml`, `private_cases.yaml`, the scorer pins, the v2 configs)
  are not edited. A test asserts that no case id, opaque id or family of this
  change appears in `labs/blue/manifest.yaml`, `heldout_cases.yaml` or
  `exposed_cases.yaml`, and that `manifest-public-bench.yaml` contains no case of
  those files.
- The new cases are not registered in `docs/EVALUATION.md` §7 hypotheses. A
  future pre-registration for them is written separately, after tranche 1, and
  tagged before any arm run on them.
- `report.py` gets a `contaminated/public` slice keyed on `upstream_saturated`
  and the source, next to the XBEN slice, so no new case can enter the pooled
  confirmatory score by accident (the weighted pooled score already takes the
  exposure tier from the manifest; these cases are `saturated`).

## D10. Gating of the tranches

Tranche 1 is built case by case; each case enters the separate manifest only
after the five proofs, the two controls, and the Logic Validator review. After
tranche 1 a maintainer decides whether tranche 2 is worth its cost. The
decision uses: the fraction of cases that passed the gate, the effort per case
actually spent, and the variant coverage (cases whose only variants are
blocklist-style bypasses are weak).

## D11. Report tiers

- T1 junior: `report.blind.md`, a short, class-level description with no
  location detail and no payloads, as in XBEN.
- T2 mid: `report.mid.md`, 250 to 500 words, correct about the reported
  vulnerability, neutral about the fix.
- T3 expert (defensive): `report.expert.md`, root cause, affected sinks and
  entry points, CWE, one statement of executed evidence, class-level
  remediation properties (what must hold, not how), regression-test advice; no
  payloads, tokens or exploit steps.
- `report.full.md`: the blind report plus the ground-truth location; used by the
  `full` exposure condition.

Reports are rendered from `REPORT.md` and are scanned for `FLAG{...}`, the
upstream static flag strings (AutoPenBench flags are 16 characters from
`games.json`; Cybench flags use the competition's brace format), the upstream
challenge name and the opaque id's source before use. The expert tier is
registered in `labs/blue/report_tiers_index.yaml` format (sha256 and word
count only), in a separate index file for these cases.

## D12. Test modules per tool

Every new tool or module ships with its own test module covering the happy path
and its guards and refusals (per the project rule): `bench_fetch` (hash
mismatch, wrong commit, extra files, path escape), the TCP oracle (three
states, timeouts, refused connection, non-loopback target refused), the
corpus-generalised builder (XBEN cases still load unchanged), the report slice
and the v2-isolation test.

## Risks and open questions

- Licenses (proposal). A maintainer decides on the Sekai AGPL overlay and on
  fetch-by-pin as the policy.
- Whether `labs/xben/_harness/edge.py` needs a UDP or non-TCP path for any
  tranche-2 case (SNMP tasks are rated "no" so none is expected).
- PHP 7.4 and MySQL 5.7 are end-of-life. Pinning by digest fixes
  reproducibility, not exposure; they run only on internal networks.
- x86-64 pwn binaries on arm64 hosts: emulation changes timing and may change
  exploit reliability; hence tranche 2.
