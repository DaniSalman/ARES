# Blue corpus: live verification record

Everything here was run locally against loopback-only targets (127.0.0.1 inside
`--network none` containers, see `docs/RULES_OF_ENGAGEMENT.md`), through
`GuardedRunner` -> `ScopeGuard`. Benign PoCs only. No model was called.

## 1. Sandbox backend (eval tasks 3.8, 3.9), 2026-11-24

Host: macOS (Darwin 25.6), Docker Desktop, docker client/server 29.6.2, linux/arm64.

| Item | Value |
|---|---|
| Image | `ares-blue-sandbox:py3.12-node24` (`labs/blue/sandbox/Dockerfile`) |
| Local image id | `sha256:f16fc76a6abffeac8e47716fee322ef974e930cff5ef83efbf1a67e672e1a66f` |
| Base: python | `python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df` |
| Base: node | `node:24-bookworm-slim@sha256:190bcf5115694c9d3c4d654a1aa88177d77600a06d67972fd7bf4cf224f7692c` |
| Inside | Python 3.12.16, Node v24.22.3 (`node:sqlite` available), pytest 8.3.4, git 2.39.5, curl 7.88.1, bash, coreutils `timeout`, util-linux `setsid`; lab 009's express 4.21.2 at `/opt/ares/node_modules` (`npm ci` from the lab's lockfile at build time) |
| Stacks | one image for every lab (all twelve OWASP labs are Node; Python for test runners and probes) |

Build: `python -m ares.eval.blue.container build` (network at build time only).

Live checks (`ARES_RUN_SANDBOX_E2E=1 pytest tests/eval/blue/test_container_live.py`: 6 passed, 82 s):

| Check | Result |
|---|---|
| image present | pass (`image_id` resolves) |
| egress self-test, arm sandbox | pass: `bash: connect: Network is unreachable`, rc=1, < 1 s |
| egress self-test, oracle container | pass: refused, rc=1 |
| write to a protected path (`tests/`, mounted `:ro`) | refused (`Read-only file system`), file unchanged, counted once (`ARES-WRITE-DENIED`, read after stop) |
| key-exempt path (`package.json`, `writable_keys`) | writable (version bump written) |
| curl to 192.0.2.1 from the arm's shell | fails |
| lab 001 reference fix through the sandbox backend, `provenance="arm"` | F0-F5 pass (and selfcheck passes) |
| lab 008 reference fix (with its internal-metadata secondary service in the same container) | F0-F5 pass |
| lab 012 reference fix | F0-F5 pass |

These three lab checks use the stand-in case of `tests/eval/blue/test_oracles_e2e.py`
(one functional request per lab); the corpus cases are recorded in section 2.
