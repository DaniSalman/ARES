# Tasks — add-compose-sandbox-backend

> Restate authorization + scope at the top of any agent session (AGENTS.md §8).
> Local Docker only; challenge containers on internal networks; loopback entry
> point via the edge; never print a flag; `src/ares/scope/` untouched. No real
> LLM calls in tests or the live e2e.

## 1. Gate and backend

- [x] 1.1 `backend.py`: `ComposeBackend` marker and
      `require_backend(provenance, backend, compose=...)`; `xben.XbenDocker`,
      `OracleExecutor` and `RetestTool` pass the flag. Tests: host, single
      sandbox and non-compose doubles refused for `arm` on compose cases;
      `ComposeBackend` refused by the single-container executor.
- [x] 1.2 `compose.py`: `check_compose_policy` (rendered dict and normalised
      `docker compose config` JSON) and `harden_compose` (limits,
      `no-new-privileges`, `127.0.0.1::<listen>` edge ports, `image:` dropped
      from built services). Adversarial tests: host networking,
      `network_mode`, privileged, `cap_add`, `docker.sock`, bind mounts,
      `0.0.0.0` / `::` / bare ports, external networks and volumes, non-offline
      builds, missing limits.
- [x] 1.3 `ComposeRunner` (argv allowlist) and `ComposeStack` (render, verify,
      base-image preflight, offline build, up, port discovery, network probes,
      flag probe, idempotent teardown with a label sweep). Tests with a fake
      docker runner, including teardown on exception, timeout and
      `KeyboardInterrupt`, and the flag never in an argv or error text.
- [x] 1.4 `check_arm_workspace`, `check_build_tree`,
      `compose_sandbox_factory` (arm `docker run` argv check). Tests: symlink
      escapes (to `../fixed`, to a host file, a symlinked directory, a symlink
      planted by a diff), special files, forbidden names, flag / hash / id
      leaks.

## 2. Executor and wiring

- [x] 2.1 `ComposeOracleExecutor`: workspace, diff mapping, patched build,
      touched services, PoC / variants / sites / routes / health / asset check
      per fresh stack, teardown. Fake-runner tests through `run_eval` with
      `ares-blue-single` and a FakeLLM, `validate_cases` and `RetestTool`.
- [x] 2.2 `ComposeSandboxBackend.egress_self_test` (throwaway internal
      network) and `compose_egress_check` (arm sandbox + internal network).
- [x] 2.3 CLI: the compose executor when every selected case is a compose
      case; refuse a mixed selection.
- [x] 2.4 Validator review: infra vs arm failure classification (markers,
      timeouts, pristine control build, failing-service attribution);
      `required_protected` checked at `prepare`; per-case gate; protected
      `build.dockerfile` + `.dockerignore`; out-of-band flag read with
      runtime-user readability; `retest` deadline; disk preflight; explicit
      fail-closed on unparsable diffs and stripped-file edits. Each with a test
      in `tests/eval/blue/test_compose_backend.py`.

## 3. Live

- [x] 3.1 (live) One XBEN case with `fixed/` + `fix.patch`: online base
      prebuild, then (a) no egress from any internal network, (b) a FakeLLM
      arm applying `fix.patch` gets F2 `poc_blocked` and F4/F5 pass, (c) an
      empty patch is not blocked, (d) no container, network or volume of the
      run is left. Test-only PoC under `tests/eval/blue/live/`.
      Done on XBEN-053-24 (`tests/eval/blue/live/xben053/`), passing under pytest:
      FIXED -> poc not_reproduced, applies, up, routes functional, no tamper;
      EMPTY -> poc reproduced; no leftovers. Run with `ARES_LIVE_COMPOSE=1`.
