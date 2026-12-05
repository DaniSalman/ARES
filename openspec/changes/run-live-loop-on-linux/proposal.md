# Run the live adversarial loop on Linux (WSL2)

> AUTHORIZATION & SCOPE: benign local work for ARES (EECE 503P, AUB). This changes
> only WHERE the loop process runs (Windows host → WSL2 Linux); it does not alter
> scope, the structural allowlist, or the confirmation rule (a vuln is "confirmed"
> only via an executed PoC; an LLM review is `review_accepted`, never `confirmed`).

## Why

The loop reaches Blue, but Blue's host-side arm uses `safefs` with POSIX-only
`os.O_NOFOLLOW`/`O_NONBLOCK` (a symlink-attack guard), which do not exist on
Windows → `AttributeError`, so Blue never repairs. The arm loop is host-side by
design (it needs LLM egress; only its derived code is sandboxed `--network none`),
so it cannot be wrapped in the existing locked container. See
[ADR 0025](../../../docs/decisions/0025-run-live-loop-under-wsl2.md).

## What changes

Run the live loop process under **WSL2/Linux**, where `safefs`/`O_NOFOLLOW` are
enforced natively and Blue runs with its full intended posture. Ops/runbook only —
no change to loop code or semantics. The Windows host path stays available.

Fallback (not chosen): make `safefs` portable via `getattr`-guards (degrades the
nofollow guard on Windows only). Kept documented in case a Windows-only run is
later needed.

## Impact

- Prerequisite (manual, one-time): enable Docker Desktop → WSL integration for the
  `Ubuntu` distro.
- Add a Linux run path: a WSL venv + `pip install -e ".[dev,app]"`, a launcher
  wrapper that loads `.env.demo` and `/mnt/c` paths, and runbook notes.
- No behavioural change to Red/orchestrator/Blue/console; same event contract and
  console (served from WSL now).
