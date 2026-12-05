# ADR 0025 — Run the live adversarial loop under WSL2/Linux (for Blue's host-side arm)

- **Status:** PROPOSED (owner-directed, this session). Needs the usual deciders'
  sign-off before ACCEPTED. Additive/ops: no change to the loop's semantics,
  scope, or the confirmation rule.
- **Date:** 2026-12-05
- **Relates to:** [ADR 0024](0024-red-engine-hang-and-cleanup-guards.md) (CAI engine
  reliability), the live launcher (`src/ares/live/launcher.py`), the Blue arm
  (`src/ares/blue/`, `src/ares/eval/blue/`).

## Context

The review-first loop now runs end-to-end up to Blue: CAI discovery → report →
orchestrator review → **accept_for_blue** (the critical `alg=none` JWT bypass was
accepted). Blue then crashes on the Windows host with
`AttributeError: module 'os' has no attribute 'O_NOFOLLOW'`.

Root cause: the Blue arm's safe-file layer `src/ares/eval/blue/safefs.py` uses
**POSIX-only** `os.O_NOFOLLOW` / `os.O_NONBLOCK` (a symlink-attack guard) at its
runtime call sites (122, 169); `architecture.py:76` has the same. These flags do
not exist on Windows.

Crucially, the arm's **Python agent loop runs on the host by design** and uses
`safefs` there; only the arm's *untrusted derived* code (shell, tests, PoC) runs
in the `--network none` Docker sandbox. The arm loop itself needs LLM network
access, so it **cannot** run inside that locked sandbox — ruling out a
"sandbox-the-arm" wrapper. `safefs` is inherently host-side.

## Decision

Run the ARES **live loop process on Linux (WSL2)** rather than the Windows host.
Then `safefs`/`O_NOFOLLOW` are enforced natively and Blue runs with its full
intended security posture — no code weakening.

### Alternatives considered

| Option | Verdict |
|---|---|
| **A. Run the loop under WSL2/Linux** (chosen) | Faithful: `O_NOFOLLOW` fully enforced; Blue on Linux as designed. Ops setup only (Linux venv, Docker-from-WSL, `/mnt/c` paths). |
| B. Make `safefs` portable (`getattr`-guard the flags) | Quick, pure code, but the symlink-nofollow guard becomes a **no-op on Windows** — a (small, workspace-local) security degradation. Kept as a documented fallback. |
| C. New "arm-in-container" image with `ares` installed | Infeasible as a security sandbox: the arm loop needs LLM egress, which the sandbox forbids; and it diverges from the host-arm design. Rejected. |

## Consequences / prerequisites

- **Docker Desktop → WSL integration for the `Ubuntu` distro must be ON** (today
  it is off: `docker` is absent in Ubuntu). The daemon is shared, so images built
  from Windows are visible once integration is enabled.
- A Linux venv (`python3 -m venv`) with `pip install -e ".[dev,app]"` inside WSL;
  Ubuntu's Python is 3.14, matching the Windows venv.
- `CLASSMATE_PREP` and other paths resolve under `/mnt/c/...` in WSL; `.env.demo`
  is read CRLF-safe already.
- The Windows host workflow stays available; this is an additional, preferred way
  to run the live loop (and the only one where Blue runs correctly today).
- **CAI sandbox uid (Linux only):** on a native-Linux host the `/work` bind mount
  is owned by the host user, so the CAI container must run as that uid:gid or it
  cannot create `/work/.cai` (EACCES → 0-step run). Added an **opt-in**
  `ARES_RED_CONTAINER_USER` (the WSL wrapper sets it to `$(id -u):$(id -g)`);
  unset on Docker Desktop, so Windows/Mac behaviour is unchanged. This mirrors the
  Blue sandbox, which already pins the host uid:gid.
