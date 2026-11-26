# Add the multi-container (compose) sandbox backend

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for
> ARES (EECE 503P, AUB). Arm-derived code for multi-service cases (the XBEN
> cases in `labs/xben/`, later CVE cases) runs ONLY in local Docker
> containers on `internal: true` networks with no egress. The single entry
> point is published on `127.0.0.1` by the team-authored edge forwarder.
> Every `docker` call and every oracle goes through `GuardedRunner` →
> `ScopeGuard` with a `localhost` / `127.0.0.1` target. This change does NOT
> modify `src/ares/scope/` and does not widen the allowlist. Rule #2 holds: a
> fix counts as blocking the vulnerability only from an executed PoC against
> the rebuilt stack.

Depends on `add-blue-eval-protocol` (execution backends, provenance, oracle
executor, run loop, spend cap) and `add-xben-remediation-cases` (compose
rendering, fresh flags, two-step builds, Blue workspace exclusions).

## Why

`add-xben-remediation-cases` task 1.5 put XBEN builds behind the provenance
gate and refused `arm` provenance "until the sandbox backend exists". The only
sandbox backend today (`DockerSandboxBackend`) runs ONE oracle container with
`--network none`: a multi-service compose stack cannot run inside it. So no
Blue arm can be scored on XBEN or any other multi-service case. This change
adds the backend that runs those cases with the same guarantees as the
single-container sandbox, and makes it the ONLY way `arm` provenance reaches a
compose case.

## What Changes

- **New backend** `ComposeSandboxBackend` (`src/ares/eval/blue/compose.py`), a
  subclass of a new marker `ComposeBackend(SandboxBackend)` in `backend.py`.
- **Provenance gate, tightened.** `require_backend(..., compose=True)`: `arm`
  provenance on a compose case passes only for a `ComposeBackend`. The host
  backend, the single-container sandbox and every test double that is not a
  `ComposeBackend` are refused before any `docker` command. Conversely, the
  single-container `OracleExecutor` refuses a `ComposeBackend` for `arm`
  provenance (its runner is the host runner).
- **Arm workspace** = the Blue copy of `upstream/` only
  (`build_blue_workspace`), re-checked by `check_arm_workspace`: no symlink, no
  special file, no `.env`, no `fixed/` or reference tree, no oracle, flag,
  report, `case.yaml`, upstream hash or XBEN id. Protected paths are mounted
  read-only by the existing arm sandbox.
- **Arm tool container**: the existing `DockerSandbox` with `--network none`.
  It does NOT reach the app services (decision D2 in `design.md`); the arm
  tests its patch with `retest`, which rebuilds and attacks the stack on the
  oracle side and returns only the three-state result.
- **Patch → rebuild**: the arm's diff is mapped back to upstream names, applied
  with `git apply` to a fresh oracle-side copy of `upstream/`, refused if it
  plants a symlink or special file, protected files are restored from
  `upstream/`, and only the services whose build context the diff touched are
  built from the patched tree. Builds are offline (`build.network: none`,
  `pull_policy: never`), and every base image must already be local with the
  digest recorded by the one-time online prebuild.
- **Compose policy check** on the rendered file AND on `docker compose config`'s
  normalised output: internal networks only (the edge network aside), no host
  network or `network_mode`, no `privileged`, no `cap_add`, no devices, no
  host namespaces, no bind mounts or `docker.sock` in challenge services, no
  external networks or volumes, no host-file configs/secrets, ports only on
  the edge and only on `127.0.0.1`, offline builds, resource limits on every
  service.
- **Per-run isolation**: project `ares-cbx-<12 hex>`, Docker-assigned loopback
  host ports (`127.0.0.1::<listen>`, read back with `docker compose port`), a
  fresh `FLAG{<32 hex>}` per run passed to PoCs only through the environment
  (`ARES_RUN_FLAG`), never in an argv, a log or the arm's view.
- **Teardown on every path** (normal return, exception, timeout,
  `KeyboardInterrupt`): `down -v --remove-orphans --rmi local`, the rendered
  file deleted, and a label sweep that reports any leftover container, network
  or volume.
- **Egress self-tests**: before scored runs, a probe container on a throwaway
  `--internal` network must fail to reach `192.0.2.1`; after every stack start,
  the same probe on each of the project's internal networks, plus a check that
  every challenge container is attached only to internal networks.
- **Integration**: `ComposeOracleExecutor` (an `OracleExecutor` subclass) gives
  `run_eval`, `validate_cases` and `RetestTool` the surface they already use.
  `run.py`, the BlueAgent arms, the spend cap and the budget are unchanged. The
  CLI picks this executor when every selected case is a compose case and
  refuses a mixed selection.

## Scope boundary

- **In scope (v1):** the backend, the policy check, the executor for F0–F2,
  F4, F5, F6 and variants on compose cases, the egress self-tests, teardown,
  CLI wiring, unit tests with a fake docker runner, and one live end-to-end
  run on one XBEN case with a scripted FakeLLM (no real model call).
- **Out of scope / deferred:**
  - running arm-emitted tests (3.6) and `unit_cmd` (F3) for compose cases:
    both are arm-derived code that would need a container on the internal
    network; compose cases with `unit_cmd` are refused, and emitted tests are
    recorded as not executed (limit, see `design.md`);
  - letting the arm's tool container reach the app (D2);
  - DNS-forwarding probes on internal networks (relies on Docker ≥ 26 not
    forwarding external DNS on internal networks; recorded as a limit);
  - authoring XBEN PoCs, variants, functional tests or manifest entries (owned
    by `add-xben-remediation-cases`); the live e2e uses a test-only PoC under
    `tests/`;
  - Red-side changes; `src/ares/scope/`.

## How scope still constrains this

- Every `docker` command runs through `GuardedRunner` with target `localhost`;
  every PoC, functional test and probe with target `127.0.0.1:<port>`.
- The backend's runner refuses every argv except the container runtime,
  `git apply`, and the case's team-authored oracle scripts.
- Challenge services sit only on `internal: true` networks; the edge forwarder
  publishes only on `127.0.0.1`; the arm's tool container has no network.

## Impact

- **New:** `src/ares/eval/blue/compose.py`;
  `tests/eval/blue/test_compose_backend.py`;
  `tests/eval/blue/live/` (the live e2e, skipped without Docker or
  `ARES_LIVE_COMPOSE=1`, with the test-only PoC for one case).
- **Changed:** `src/ares/eval/blue/backend.py` (`ComposeBackend`,
  `require_backend(compose=...)`), `src/ares/eval/blue/xben.py` (arm
  provenance needs a `ComposeBackend`), `src/ares/eval/blue/oracles.py` and
  `retest.py` (pass the compose flag), `src/ares/cli.py` (executor choice),
  `tests/eval/blue/test_xben_infra.py` (the gate test now expects refusal for
  non-compose sandbox doubles).
- **Supersedes** the clause "arm runs on them stay blocked until the sandbox
  backend exists" of `add-xben-remediation-cases` (requirement "Execution
  backend and provenance", task 3.2): arm runs on XBEN cases are allowed
  through this backend only.
