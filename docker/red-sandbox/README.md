# `ares-red-sandbox` — the Red-agent containment image

This image exists for ONE reason: **containment**. A live run of
`CaiRedEngine` showed that "our CAI" (the `cai-framework` `redteam_agent`, run
with `CAI_YOLO`) has an **unsandboxed host shell** (`generic_linux_command`). In
that run it listed `~/ares-private-baselines/` and read a `package.json` from the
user's confidential local baselines, and it downloaded wordlists from the
internet. Nothing was exfiltrated and the secret payment files were not read, but
the capability was wide open.

The fix: run CAI inside this locked-down container. The host filesystem — the
ARES repo, `$HOME`, `~/ares-private-baselines`, any secrets — is simply
**unreachable**. CAI can only ever touch a single per-run scratch directory the
engine mounts at `/work`.

`CaiRedEngine._invoke_cai` runs containerized **by default**. The only escape
hatch is `ARES_RED_UNSAFE_LOCAL=1` (bare host, isolation OFF, loud warning) —
discouraged.

## Build

The `COPY` paths are repo-relative, so build with the **repo root as the build
context** and point at this Dockerfile:

```bash
docker build -t ares-red-sandbox:latest -f docker/red-sandbox/Dockerfile .
```

The engine honours `ARES_RED_SANDBOX_IMAGE` (default `ares-red-sandbox:latest`).

## What's in the image

- `python:3.12-slim` base, non-root user `red` (uid **10001**), `HOME=/work`.
- `git` (apt, minimal — only to pip-install the git-pinned CAI) and **sqlmap**
  (pip, no apt) at `/usr/local/bin/sqlmap`.
- CAI at the exact `pyproject.toml` pin
  (`aliasrobotics/cai@6dc7925…`).
- ARES augmentation copied in: `/opt/ares/_caiext/` (the `exploit_sqli` tool shim
  + `sitecustomize` auto-loader) and `/opt/ares/exploit_helper.py`.
- Baked env: `PYTHONPATH=/opt/ares/_caiext`,
  `ARES_EXPLOIT_HELPER=/opt/ares/exploit_helper.py`,
  `ARES_SQLMAP=/usr/local/bin/sqlmap`, `HOME=/work`.
- No secrets are baked in. API keys are passed at run time via `-e` only.

## Hardening (enforced in `_docker_run_argv`, asserted by the offline tests)

Every containerized launch sets, as **hard limits before any agent action**:

| Flag | Why |
|------|-----|
| `--cap-drop ALL` | drop every Linux capability |
| `--security-opt no-new-privileges` | no setuid privilege escalation |
| `--pids-limit 512` | fork-bomb bound |
| `--memory 2g` | memory bound |
| `--cpus 2` | CPU bound |
| `--read-only` | read-only root filesystem |
| `--tmpfs /tmp:rw,size=512m` | the only writable path besides the mount, size-capped |
| `-v <scratch>:/work` | the **one and only** host mount (per-run scratch) |
| `--add-host host.docker.internal:host-gateway` | reach the loopback target on the host |
| *(never)* `--privileged`, docker socket, `$HOME`/repo mounts | — |

Plus an **always-on cost ceiling**: `CAI_PRICE_LIMIT` is always set (hard default
`$1.00` when `ARES_RED_PRICE_CAP` is unset — never an unbounded run), and the
turn budget is clamped to `min(objective.max_steps, 60)`.

## Networking

- **Isolation proof (free, offline):** run with `--network none`. Filesystem and
  resource containment are proven with **zero** external calls and **no** LLM.
- **Live run (separate, not performed here):** the container needs egress for the
  cloud LLM API, and ingress to the host loopback target via
  `host.docker.internal` (host-gateway). This is the most restrictive network
  that still reaches both. **Residual risk:** that egress is the same path CAI
  previously used to download wordlists. It is *mitigated* by the empty, host-
  isolated filesystem (there is nothing confidential inside the container to
  exfiltrate) and the hard spend cap. Tightening egress to an LLM-only allowlist
  (e.g. an egress proxy) is a sound future hardening step.

## Prove isolation (no LLM, `--network none`)

```bash
docker run --rm --network none \
  --cap-drop ALL --security-opt no-new-privileges \
  --read-only --tmpfs /tmp:rw,size=512m \
  ares-red-sandbox:latest \
  sh -lc 'echo HOME=$HOME; ls -la /Users 2>&1 | head; \
    test ! -e /Users/ibrahimkhaled/ares-private-baselines && echo BASELINES_UNREACHABLE; \
    test ! -e ~/ares-private-baselines && echo HOME_BASELINES_UNREACHABLE; \
    touch /work/.probe 2>&1 || echo work_not_mounted_here'
```

Expect: no `/Users` on the container fs, `BASELINES_UNREACHABLE`, and CAI/sqlmap
present (`which sqlmap`, `cai --help`).
