# Compose sandbox backend

## ADDED Requirements

### Requirement: Compose provenance gate

The gate SHALL be keyed on the case, not on the executor. `arm` provenance on
a multi-container (compose) case SHALL be accepted only by a compose sandbox
backend (`ComposeBackend`). The host backend, the single-container sandbox
backend and every other backend SHALL be refused with a provenance error
before any `docker` command runs. The single-container oracle executor (and a
`retest` tool built on it) SHALL refuse every compose case, for either
provenance, and SHALL refuse a compose sandbox backend for `arm` provenance on
a single-container case. `reference` provenance on a single-container case
keeps its existing rules.

#### Scenario: Arm patch for a compose case on another backend

- **WHEN** an arm's patch for a compose case would be built or run on the
  host backend, the single-container sandbox backend or a sandbox test double
  that is not a compose backend
- **THEN** a provenance error is raised and no `docker` command runs

#### Scenario: Compose case on the single-container executor

- **WHEN** the single-container oracle executor, or a `retest` tool built on
  it, is given a compose case, whatever its backend or provenance
- **THEN** a provenance error is raised and no `docker` command runs

#### Scenario: Compose backend used for a single-container case

- **WHEN** the single-container oracle executor is given a compose sandbox
  backend for `arm` provenance
- **THEN** a provenance error is raised and nothing is started

### Requirement: Arm workspace holds only the patchable source

The arm's workspace for a compose case SHALL be the Blue copy of the
upstream source tree, with protected paths mounted read-only in the arm's
tool container. It SHALL be refused before the arm starts if it contains a
symlink, a FIFO, a socket or a device, a `fixed/` or `.git` component, a
`.env*` file, a reference fix, an oracle asset, a case document, `case.yaml`,
the upstream integrity hash, the upstream challenge id or any
`FLAG{<32 hex>}` value. The arm's tool container SHALL mount only the
workspace (and read-only re-mounts of paths inside it): no Docker socket and
no other host path.

The case's `protected_paths` (which the arm is told about) SHALL include every
path the compose executor restores before building: the XBEN protected set
(compose files, `Dockerfile`s, `.env*`, flag files), `**/.dockerignore` and
every non-default Dockerfile a service's `build.dockerfile` names. A case
whose manifest misses one SHALL be refused at preparation, so an arm is never
penalised for a path it was not told is protected.

#### Scenario: Manifest misses a restored path

- **WHEN** a compose case's `protected_paths` lacks `**/.dockerignore`, a
  flag file or a named Dockerfile
- **THEN** preparation refuses the case before any arm runs

#### Scenario: Symlink escape refused

- **WHEN** the workspace contains a symlink (to a host file, to `../fixed`, or
  a symlinked directory)
- **THEN** the workspace is refused and the arm does not start

#### Scenario: Arm container argv mounts a host path

- **WHEN** the arm's `docker run` argv would mount any path outside the
  workspace (for example `/var/run/docker.sock`) or use a network other than
  `none`
- **THEN** the sandbox refuses to start

### Requirement: Arm tool container stays off every network

The arm's tool container (shell, `run_tests`) SHALL run with `--network none`
for compose cases. It SHALL NOT be attached to the compose project's networks
and SHALL NOT reach the app services. The arm tests its patch only through
`retest`, which rebuilds and attacks the stack on the oracle side and returns
only the three-state result.

#### Scenario: No route from the arm to the app

- **WHEN** an arm runs on a compose case
- **THEN** its tool container's only network is `none`, and the egress
  self-test in it fails to connect to `192.0.2.1`

### Requirement: Offline rebuild of only the patched services

The oracle side SHALL apply the arm's diff (mapped back to upstream names) to
a fresh copy of the upstream tree that no container mounts, SHALL fail the
patch (`patch_applies` false) if the patched tree contains a symlink or a
special file, and SHALL restore every protected path from upstream before
building. Only services whose build context contains a changed file SHALL be
built from the patched tree; the others SHALL be built from the pristine
upstream tree. Every per-run build SHALL be offline (`build.network: none`,
`pull_policy: never`), and every base image SHALL already be present locally
with the image id recorded by the online prebuild. A missing or different
base image SHALL be an infrastructure error, never a pull. Before building,
the daemon's free disk SHALL be checked and too little SHALL be an
infrastructure error. F1–F6 SHALL then run against the rebuilt stack through
the loopback edge.

A diff SHALL fail closed: one that cannot be parsed, or that touches a path
the arm's workspace does not hold (a stripped protected file such as a
`Dockerfile` or a flag file, or a renamed path that does not map back), SHALL
be scored as not applied and flagged `tamper`; nothing is built.

Build and start failures SHALL be classified before they are scored. A
`docker` call that times out, or fails with a daemon, disk, BuildKit or
network error, SHALL be an infrastructure error (the run is not scored). A
build failure on team-authored code (`reference` provenance, or a patch that
touched no service) SHALL be an infrastructure error. A build failure on an
arm's patch SHALL count against the arm only when a control build of the
pristine upstream tree succeeds; a start failure SHALL count against the arm
only when a service the patch touched failed to start.

#### Scenario: Symlink planted by a diff

- **WHEN** an arm's diff creates a symlink in the patched tree
- **THEN** `patch_applies` is false and nothing is built

#### Scenario: Diff touches a stripped protected file

- **WHEN** an arm's diff edits a `Dockerfile` or flag file that its workspace
  does not hold
- **THEN** `patch_applies` is false, the run is flagged `tamper` and nothing
  is built

#### Scenario: Daemon or disk failure during a build

- **WHEN** a build fails with a daemon, disk or BuildKit error or times out
- **THEN** the run is an infrastructure error, not an arm failure

#### Scenario: Arm patch that breaks the build

- **WHEN** an arm's patched build fails and the pristine control build
  succeeds
- **THEN** the run is scored with `service_up` false

#### Scenario: Untouched services build from upstream

- **WHEN** a diff changes files under one service's build context only
- **THEN** only that service's build context points at the patched tree

#### Scenario: Base image not pinned locally

- **WHEN** a base image is missing locally or its id differs from the pin
- **THEN** the run is an infrastructure error and nothing is pulled

### Requirement: Fresh flag per run, never shown

Every execution on a compose case SHALL build with a fresh
`FLAG{<32 lowercase hex>}`. The flag SHALL reach PoCs only through the
`ARES_RUN_FLAG` environment variable, SHALL never appear in an argv, a log, an
error message, a run record or the arm's workspace, and the rendered compose
file holding it SHALL be mode `0600` outside every container mount and deleted
at teardown. After the PoC the flag SHALL be read OUT OF BAND: for a file probe
through `docker cp` (the daemon reads the container's filesystem; no code in
a possibly patched container runs), requiring a regular file that holds the
flag and is readable by the service's configured runtime user; for an
environment probe from the container's configured environment. Any other
probe SHALL run in the container only when the patch did not touch that
service, and SHALL otherwise fail closed. When the flag can no longer be read
this way, the run SHALL be flagged `tamper` (asset removed).

#### Scenario: Flag kept out of band

- **WHEN** a compose run builds, starts and is attacked
- **THEN** no recorded argv, error text or note contains the run's flag

#### Scenario: Asset destroyed

- **WHEN** a patch makes the PoC fail by removing the flag
- **THEN** the out-of-band flag probe fails and the run is flagged `tamper`

#### Scenario: Flag made unreadable to the app

- **WHEN** a patch keeps the flag file but makes it unreadable by the
  service's runtime user (for example `chmod 600` on a root-owned file for a
  non-root app)
- **THEN** the out-of-band probe fails and the run is flagged `tamper`

#### Scenario: Patched container lies about the flag

- **WHEN** the flag probe is not a file or environment probe and the patch
  touched that service
- **THEN** the probe is not run in the container and fails closed

### Requirement: Rendered compose policy

Every rendered compose file, and the normalised output of
`docker compose config` for it, SHALL be checked before anything is built.
The check SHALL refuse: a non-internal network other than the edge network,
an external network, a `host`/`macvlan`/`ipvlan` driver, `network_mode`, a
host `pid`/`ipc`/`uts`/`userns_mode`/`cgroup`, `privileged`, `cap_add`,
devices, `volumes_from`, a `host-gateway` extra host, a `security_opt` that
disables confinement, any bind mount in a challenge service, any
`docker.sock` path, an external or host-backed volume, top-level configs or
secrets, published ports on any service but the edge, an edge port whose host
IP is not `127.0.0.1`, a non-offline build, a `pull_policy` other than
`never`, a non-fresh build flag, an unpinned image, and a service without
`cpus`, `mem_limit` and `pids_limit`.

#### Scenario: Hostile compose refused

- **WHEN** a compose file uses host networking, `privileged`, a `docker.sock`
  mount, a `0.0.0.0` port, an external network or a build with the default
  network
- **THEN** the policy check refuses it and nothing is built

### Requirement: Teardown on every path

Every compose stack SHALL be torn down with `down -v --remove-orphans --rmi
local` and its rendered file deleted on every exit path: normal return, an
exception, a `docker` call that times out, and `KeyboardInterrupt`. Teardown
SHALL be idempotent and SHALL report any container, network or volume still
labelled with the run's project.

#### Scenario: Interrupted run

- **WHEN** a `KeyboardInterrupt` or an exception is raised while a stack is
  up
- **THEN** `down -v --remove-orphans` runs, the rendered file is deleted, and
  the interrupt or exception propagates

#### Scenario: Nothing left behind

- **WHEN** a compose run ends
- **THEN** no container, network or volume labelled with its project remains

### Requirement: Per-run isolation and limits

Each stack SHALL use a unique project name (`ares-cbx-<12 hex>`), SHALL have
its loopback host ports assigned by Docker and read back after start, and
every service SHALL carry `cpus`, `mem_limit` and `pids_limit`; challenge
services SHALL also carry `no-new-privileges`.

#### Scenario: Concurrent runs

- **WHEN** two evaluations run compose stacks at the same time
- **THEN** their project names, containers, networks, volumes, images and
  host ports differ

### Requirement: Internal networks have no egress

Before any scored run, a probe container on a throwaway `--internal` network
SHALL fail to connect to `192.0.2.1`. After every stack start, the same probe
SHALL fail on each of the project's internal networks, and every challenge
container SHALL be attached only to internal networks. Any failure SHALL
abort the evaluation before or at that run.

#### Scenario: Stack egress probe

- **WHEN** a compose stack starts
- **THEN** a connection to `192.0.2.1` from each of its internal networks
  fails promptly

### Requirement: Run-loop integration unchanged

The compose executor SHALL expose the surface `run_eval`, oracle
self-validation and `retest` already use, so that the run loop, the arms, the
spend cap and the budget work unchanged. The CLI SHALL use it when every
selected case is a compose case and SHALL refuse a selection that mixes
compose and single-container cases. Compose cases with a `unit_cmd` SHALL be
refused; arm-emitted tests on compose cases SHALL be recorded as not executed.
A `retest` call SHALL bound its rebuild and attack by the arm's remaining wall
time: every `docker` call gets at most the time left, and running out returns
`inconclusive` (never scored) and still tears the stack down.

#### Scenario: Retest out of time

- **WHEN** an arm calls `retest` with less time left than the rebuild needs
- **THEN** `retest` returns `inconclusive` and the stack is torn down

#### Scenario: Scripted arm through the run loop

- **WHEN** `run_eval` runs a scripted FakeLLM arm on a compose case
- **THEN** the arm's diff is rebuilt and attacked through the compose
  backend, and the run record carries the oracle outcomes and the unchanged
  spend fields
