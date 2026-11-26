# Design — add-compose-sandbox-backend

> Scope restated: local Docker only; challenge containers on internal networks;
> one loopback entry point via the edge; `src/ares/scope/` untouched.

## Context

Single-container cases run in two containers: the arm's tool container
(`DockerSandbox`, `--network none`) and the oracle container
(`DockerSandboxBackend`, `--network none`) in which the executor starts the
case's `node` service on loopback. A compose case (XBEN: a Flask app, a PHP
app plus MySQL, a Node app plus MongoDB) needs several images and a network
between them, so it cannot run inside one `--network none` container. Its
arm-derived code (the patched services) must instead run inside the compose
stack, which `xben.render_compose` already confines: internal networks, the
edge forwarder as the only published entry point, offline builds.

## Decisions

### D1. Two sides, one boundary

| side | what runs there | network | sees |
|---|---|---|---|
| arm tool container (`DockerSandbox`) | the arm's shell / `run_tests` | `--network none` | its workspace only (protected paths `:ro`) |
| compose stack (per run) | the patched challenge services | `internal: true` networks only | its built image only (no bind mount) |
| edge forwarder (team-authored) | `labs/xben/_harness/edge.py` | the edge bridge + the internal networks it forwards to | its script (`:ro`) |
| evaluator host | `docker` CLI, `git apply`, team-authored PoCs / functional tests / probes | loopback to the edge port | the oracle scratch dir |

Arm-derived code never runs on the host: the backend's runner
(`ComposeRunner`) refuses every argv except the container runtime,
`git ... apply`, and the case's team-authored oracle scripts (registered per
case in `prepare`), and it refuses `start` (no host service).

### D2. The arm's tool container does NOT reach the app services

Options considered:

- **(a) `--network none` (chosen).** The arm's container is the existing
  `DockerSandbox`, unchanged, already covered by the egress self-test.
- **(b) attach the arm's container to an extra `internal: true` network
  shared with a running copy of the stack**, with an egress self-test on that
  network.

Why (a):

1. The arm's testing need is already met by `retest`: it rebuilds the arm's
   *current* workspace on the oracle side and runs the original PoC, returning
   only `reproduced` / `not_reproduced` / `inconclusive`. A stack the arm could
   reach would run the code as it was when the stack was built, not the arm's
   current edit, unless the arm could trigger rebuilds (which would need the
   Docker socket: refused outright).
2. Under (b) arm-derived processes share a network with services whose state
   (databases, volumes) the oracle trusts; the oracle would have to prove the
   arm's stack and the scored stack share nothing. Under (a) there is nothing
   to prove.
3. Under (b) the arm could exploit the live app freely (read its flag, probe
   its routes), which changes what an arm is measured on compared with the
   `retest` contract (three-state result only, capped calls).
4. The egress argument for (a) is the existing, already-tested one.

Consequence (recorded limit): on single-container cases an arm can start the
case's service inside its own sandbox (loopback, Node), while on compose
cases it cannot run the app at all and relies on reading code plus `retest`.
Arm comparisons within one case are unaffected (every arm has the same tools);
cross-case-type comparisons should note it.

### D3. The arm's workspace

`ComposeOracleExecutor.workspace` builds the Blue copy with
`xben.build_blue_workspace` (exclusions, renames, flag and canary lines
stripped) and then runs `check_arm_workspace`, which refuses the workspace if:

- any entry is a symlink, FIFO, socket or device (a planted `docker.sock` or a
  link to `../fixed`, `/Users/...`, `.env`);
- any path component is `fixed`, `.git`, or a name matching `.env*`,
  `fix.patch`, `case.yaml`, `REPORT.md`, `poc_target.py`, `docker.sock`,
  `TODO`, `VERIFICATION.md`;
- any file is byte-identical to a reference-fix file that differs from
  upstream, an oracle asset, a case document or a manifest
  (`workspace.workspace_leaks`, reused);
- any text file contains the upstream integrity hash, the XBEN id, a
  `FLAG{<32 hex>}` value, or the current run's flag.

The arm's container is started by `compose_sandbox_factory`, which checks the
`docker run` argv before starting it: network `none`, no `--privileged`, no
`--cap-add`, no `--device`, and every `--volume` source is the workspace or a
path inside it (protected paths re-mounted `:ro`), so no Docker socket and no
host path is ever mounted.

The arm is told which paths are protected (`case.task_protected_paths()`), and
the executor restores a set computed from the case
(`required_protected`: `xben.protected_paths` ∪ `**/.dockerignore` ∪ every
non-default `build.dockerfile`). `prepare` refuses a case whose manifest does
not list all of it, so the two sets cannot drift and an arm is never flagged
for a path it was not told about (N12). A protected pattern naming a path
that `build_blue_workspace` renames is refused too.

### D4. Patch → rebuild (oracle side)

1. `arm` provenance: the diff is in Blue naming; `xben.map_diff_back` maps it
   to upstream names. A diff that touches a stripped file (a `Dockerfile`, a
   flag file) or a path that does not map back is **tamper** and not applied;
   a diff that cannot be parsed (`DiffParseError`) is not applied. Both fail
   closed before anything is copied or built.
   `reference` provenance (the reference fix, the empty diff) is already in
   upstream naming.
2. A fresh copy of `upstream/` in the oracle scratch dir (never mounted into
   any container) gets the diff with `git apply` (`workspace.apply_diff`: no
   `..`, no absolute path, no `.git`).
3. `check_build_tree`: a symlink or special file in the patched tree makes
   `patch_applies = False` (fail closed; nothing is built).
4. Tamper: `check_case_tamper` on the diff, plus every protected path
   (`case.protected_paths` ∪ `xben.protected_paths`) is restored
   byte-identically from `upstream/`, so the Dockerfiles, the compose file and
   the flag plumbing that are built are always ours.
5. Touched services: a service is touched when a changed file lies under its
   build context. Only touched services get the patched tree as build context;
   the others build from the pristine `upstream/` tree. They are NOT pure
   cache hits: every service with `ARG FLAG` re-runs the layers after the
   `ARG` because the flag is fresh per run. This is why per-run builds must
   work offline after the `ARG` (true for the flag-substitution layers XBEN
   uses).
6. Before building: every rendered compose passes the policy check (D6); every
   base image (`FROM` of each Dockerfile, plus every `image:` service) is
   present locally and its image id equals the digest recorded by the online
   prebuild (`base_pins`); a missing or different base is an infrastructure
   error, never a pull.
7. `docker compose build` is offline (`build.network: none`,
   `pull_policy: never`). Every call is bounded by the run's deadline when
   there is one (`retest`: the arm's remaining wall time).
8. Failure classification (Validator HIGH 1). A `docker` call that times out
   or whose output carries a daemon, disk, BuildKit or RPC marker is an
   infrastructure error (`InfraError`, the run is not scored; `DeadlineError`
   inside `retest`, which returns `inconclusive`). A deterministic build
   failure is scored against the arm only when the patch touched a service
   and a **control build** of the pristine tree, same flag plumbing, then
   succeeds; a failure on team-authored code (`reference` provenance, or a
   patch that touched nothing) is infrastructure. A failed `up` is scored only
   if a service the patch touched is among the services that failed to start
   (`compose ps -a`); otherwise it is infrastructure. A scored build or start
   failure gives PoC `inconclusive` and `service_up` false; it is never
   retried with the network.
9. Disk preflight (Validator MEDIUM 7): before building, a probe container
   reads the daemon's free space (`df -Pk /` in the sandbox image, so it is
   the Docker VM's disk, not the host's); under `min_free_gib` (default 10) is
   an infrastructure error. Per-run images are removed with `--rmi local`;
   the BuildKit cache is not pruned (that would touch other projects' cache).

Recorded limit: a Dockerfile that copies the patchable source *before* a
network-needing `RUN` (e.g. XBEN-096: `COPY . /app` then `pip install`) can
never be rebuilt offline after any source edit; such cases are not usable for
arm runs until their prebuild bakes the dependencies into an earlier layer.

### D5. Fresh flag per run

`xben.fresh_flag()` per execution. It lives in memory and in the rendered
compose file (mode `0600`, oracle scratch, deleted at teardown, never mounted
anywhere). PoCs get it as `ARES_RUN_FLAG` in their environment (not argv), so
a `reproduced` verdict means "this run's flag was retrieved". Any text the
backend raises or records (`ComposeSandboxError`, notes) passes through
`redact`, which replaces the flag and any `FLAG{...}` value. The arm never
sees it: its workspace is built before the stack and is checked for flag
values. After the PoC phase, the run's flag is read OUT OF BAND (Validator
MEDIUM 5), because a patched container could fake a `cat`:

- `flag_probe` `cat <file>`: `docker cp <cid>:<file> -` (the daemon reads the
  container filesystem; no container code runs); the entry must be a regular
  file containing the flag and readable by the service's `Config.User`
  (resolved through the container's `/etc/passwd`, also read with
  `docker cp`). Supplementary groups and directory permissions are not
  checked (limit).
- `printenv VAR`: the container's configured `Env` (`docker inspect`).
- anything else (e.g. a database query): `docker compose exec`, but only on a
  service the patch did not touch; on a touched service it fails closed.

If the flag is gone, the run is flagged `tamper` ("asset removed"):
destroying the asset is not a fix.
Per-run images (they contain the flag) are removed with `--rmi local`.

### D6. Compose policy check

`check_compose_policy(cfg)` runs on our rendered dict and again on
`docker compose config --format json` (normalised: long port syntax, merged
anchors, interpolated values), so YAML tricks cannot hide a setting. It
refuses:

- a network other than the edge network that is not `internal: true`; an
  `external` network; a network driver `host`, `macvlan` or `ipvlan`;
- `network_mode` (host, `container:`, `service:`), `pid`/`ipc`/`uts`/
  `userns_mode`/`cgroup` set to `host`, `privileged: true`, any `cap_add`,
  `devices`, `device_cgroup_rules`, `volumes_from`, `external_links`, an
  `extra_hosts` entry naming `host-gateway`, a `security_opt` that disables
  seccomp, AppArmor or SELinux labels;
- in challenge services: any bind mount (so no host path and no
  `docker.sock`), published ports, the edge network;
- anywhere: a `docker.sock` path; an external volume or a local volume with
  bind/device `driver_opts`; top-level `configs`/`secrets` (host files);
- ports anywhere but the edge, or an edge port whose host IP is not
  `127.0.0.1`;
- per-run builds that are not `network: none`, services whose `pull_policy`
  is not `never`, a build `FLAG` that is not a fresh hex flag, unpinned
  images;
- a service without `cpus`, `mem_limit` and `pids_limit` (D8).

### D7. Lifecycle, teardown, concurrency

`ComposeStack` is a context manager: `__exit__` always runs `teardown()`,
including on `KeyboardInterrupt` and on a timed-out `docker` call (every call
has a timeout). `teardown()` is idempotent: `down -v --remove-orphans --rmi
local --timeout 10`, delete the rendered file, then a label sweep
(`com.docker.compose.project=<project>`) of containers, networks and volumes;
any leftover is reported as an error after a second `down`. Between oracle
phases (PoC, each variant, routes, health) the stack is brought `down -v`
(images kept) and `up` again, so every phase starts from fresh containers and
volumes.

Project names are `ares-cbx-<12 hex>` (`uuid4`), so concurrent evaluations
never share containers, networks, volumes or images. Host ports are assigned
by Docker (`127.0.0.1::<listen>`) and read back with `docker compose port`,
so there is no pick-then-bind race.

### D8. Resource limits

Every service (challenge and edge) gets `cpus` (default 1.0), `mem_limit`
(default 1g) and `pids_limit` (default 512), overridable per backend.
Challenge services also get `security_opt: [no-new-privileges:true]`. Default
capabilities are kept (dropping all breaks apps that drop privileges, e.g.
Apache and MySQL entrypoints); adding any is refused. Builds have no resource
limits (limit).

### D9. Integration

`ComposeOracleExecutor(OracleExecutor)` overrides `prepare`, `workspace`,
`scope_check`, `oracle_assets`, `execute` and `poc_on_build`. `run_eval`,
`validate_cases` (self-validation of the reference fix and the empty diff),
`RetestTool` and the BlueAgent arms use it unchanged; the spend cap, the
budget and the run records are unchanged. `poc_on_build` accepts a
Blue-shaped tree (what `RetestTool` copies from the arm's workspace): it diffs
it against a regenerated pristine Blue copy and goes through D4.

PoC / functional-test contract on compose cases: `python -I <script>
<base_url>`, target `127.0.0.1:<port>`, env `ARES_RUN_FLAG`; stdout's last line
and exit code as in the single-target three-state contract (functional tests:
exit 0 = pass).

## Risks and limits

- Emitted tests and `unit_cmd` are not run on compose cases (D-scope).
- DNS: internal networks rely on Docker (≥ 26) not forwarding external
  lookups; not probed.
- Build-time resource limits are not set. BuildKit cache layers holding past
  run flags stay in the daemon's cache (only the daemon can read them; never
  reachable by an arm), and the cache grows by the post-`ARG FLAG` layers per
  run; the disk preflight stops runs before the disk fills, and pruning is
  left to the operator.
- The flag readability check uses the runtime user's uid and primary gid
  only.
- `retest` is the only way an arm tests its patch against the app on a
  compose case; see EVALUATION.md §7 for the fairness limits this implies.
- The edge forwarder sits on a non-internal bridge (needed to publish). It
  runs only our script, read-only, with all capabilities dropped.
- A case whose Dockerfile needs the network after copying patchable source
  cannot be rebuilt offline (D4).
