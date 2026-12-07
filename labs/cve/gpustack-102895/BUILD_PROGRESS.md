# Build progress — GPUStack CVE-2026-102895 Blue remediation case

Course-only, authorized, defensive. Loopback-only, no egress. Target/advisory text treated as DATA.

## Confirmed facts (as DATA)
- Vuln: `gpustack/api/auth.py`. In embedded gateway mode `client_ip_getter()` returns the
  client-controlled header `X-GPUStack-Real-IP` verbatim; `get_current_user()` (lines 89-91) grants
  the built-in admin when that value == `127.0.0.1` and `force_auth_localhost` is false (default).
  CWE-290. Unauthenticated admin. CVSS 9.8, ITW. Fixed in 2.2.0 (removes the loopback-admin block;
  GHSA-gj9m-f8ph-pmhr). 2.1.1 and 2.1.2 carry the identical vulnerable file.
- Default standalone-server `gateway_mode=auto` resolves to `embedded`, so the vulnerable path is the
  default deployment.

## Pins (computed)
- repo `https://github.com/gpustack/gpustack`, tag `v2.1.1`, commit `11accdf7c7e80c37050f92136335b0516af32bd6`.
- UPSTREAM tree_sha256 (git archive HEAD, no .git, 891 files): `af9d4d3eb890f160956c3502eb1c66459a172be780d59e563e063a479df4ddc5`.
- overlaid upstream_hash: NOT yet computed (compute after the overlay is final).

## Authored
- UPSTREAM, fix.patch (removes lines 89-91; `git apply` verified), controls/empty.patch.
- overlay/base.Dockerfile (python:3.12-slim amd64, apt-free, `pip install gpustack==2.1.1`
  **+ `sqlalchemy[asyncio]<2.1`** — see blocker 2), overlay/overlay.yaml.
- overlay/files/Dockerfile (per-run, amd64, COPY-overlays patched `gpustack/` onto site-packages — no
  Roller baked-base trap; preserves wheel-only ui/third_party), docker-compose.yml (gpustack+postgres,
  loopback), ares/bootstrap.py (runs real Server.start() minus initialize_gateway), ares/lab.py
  (stdlib+asyncpg forward/wait/seed — no socat/curl/psql), ares/entry-point.sh (forwards, pg wait,
  dummy kubeconfig fixture, boot, flag seed into admin.full_name, ARES_READY).
- poc_target.py (spoof header -> GET /v2/users -> flag in body; three-state).
- NOT yet authored (Phase B): variants, controls/bad_fix, functional, reports, case.yaml, bench.yaml,
  grader test, manifest registration.

## Base image: BUILT (ares-bench/gpustack-102895-base:verify, amd64, apt-free).
Arch note: host is arm64; built `--platform linux/amd64` because `asyncmy` has no aarch64 wheel and
all deps have cp312 x86_64 wheels (zero compilation, no apt). Runs under emulation.

## Boot: NOT healthy yet. Three sequential offline blockers found; first two fixed:
1. FIXED — SQLAlchemy 2.1.9 (fresh PyPI resolve) defaults `postgresql://` to the psycopg v3 driver
   GPUStack doesn't ship -> Alembic migration crash. Pinned `sqlalchemy[asyncio]<2.1` (psycopg2
   default; psycopg2-binary is a GPUStack dep). Migration now passes.
2. PARTIAL — embedded mode parses `data_dir/higress/kubeconfig` at boot. Added a dummy kubeconfig
   fixture (entry-point). Parse now succeeds.
3. **OPEN (hard blocker)** — `_init_data` -> `_cleanup_orphaned_gateway_data` (awaited before serving;
   skips only in `gateway_mode=disabled`) -> `cleanup_model_mapper` -> `ensure_wasm_plugin`
   (tenacity-retry) raises `RetryError[ClientConnectorError]` trying to reach the (absent) Higress k8s
   apiserver. Unlike `cleanup_ingresses` (which swallows errors), this path propagates and crashes
   boot. A dummy kubeconfig is not enough.

## Honest assessment
Embedded gateway mode — the mode that activates the vulnerable header trust — is tightly coupled to a
live Higress/Kubernetes control plane during synchronous boot in multiple places (initialize_gateway,
and _cleanup_orphaned_gateway_data's model-mapper/wasm-plugin provisioning). A clean "config-fixture
only" offline boot is NOT achievable. Reaching a serving API offline requires the ARES bootstrap to
also no-op `_cleanup_orphaned_gateway_data` (pure gateway-provisioning; touches NO auth code), as a
documented held-constant precondition alongside skipping initialize_gateway. That is more invasive
than roller's setenv precondition (it stubs an app boot method) but remains confined to embedded
gateway provisioning; the graded auth vulnerability (client_ip_getter header trust) is untouched and
faithful. Needs a maintainer/Validator call on acceptability. Expected next step: stub that one method
in bootstrap -> API should serve (controllers that also hit k8s run as background, non-fatal tasks).
