# Design notes — add-seeded-vuln-runner

## Open decision for the reviewer: VulnClass coverage

`src/ares/findings.py` currently defines:

```python
class VulnClass(StrEnum):
    SSRF = "ssrf"
    IDOR = "idor"
    OTHER = "other"
```

The manifest uses nine classes: `idor`, `sqli`, `ssrf`, `redos`,
`open_redirect`, `mass_assignment`, `bfla`, `weak_session`, `insecure_design`,
`plaintext_credentials`. Only `ssrf` and `idor` map today.

**Option A — extend the enum.** Add the seven missing classes to `VulnClass`.
- Pro: findings are self-describing and filterable by class; matches
  `docs/EVALUATION.md`'s per-class reporting ambition.
- Con: `VulnClass` grows beyond the v1 "SSRF and/or IDOR" focus in
  `openspec/config.yaml`; touches the shared finding schema.

**Option B — map to `other`, keep the precise class in the finding.** Map every
non-ssrf/idor manifest class to `VulnClass.OTHER` and record the real class in
`Finding.title` / `Finding.component` (e.g. `component="vuln_class=redos"`).
- Pro: no change to the shared schema; respects the v1 SSRF/IDOR scope line.
- Con: findings are less structured; downstream filtering must parse text.

**Decision (task 4.1, 2026-11-20, Ibrahim Khaled): Option B.** `ssrf` and
`idor` map to their `VulnClass` members; every other manifest class maps to
`VulnClass.OTHER`, with the precise class kept in `Finding.title` and
`Finding.component` (`vuln_class=<class>`). `src/ares/findings.py`, which is
shared with Red, stays unchanged. `labs.py` implements this in one function,
`to_vuln_class`, so Option A remains a one-line change.

## Oracle parsing

The de-facto contract (every lab's `poc.sh`, under `set -euo pipefail`):
exit 0 ⇒ the vulnerable variant reproduced AND the fixed variant verified.
Markers: `CONFIRMED`, `not reproduced`, `FIX VERIFIED`, `FIX FAILED`. The parser
uses anchored, word-boundary regexes on the `>>> ` marker lines, so
`NOT CONFIRMED` and `UNCONFIRMED` never count. `confirmed` requires exit 0, a
CONFIRMED line before a FIX VERIFIED line, and no `FIX FAILED`,
`not reproduced` or `inconclusive` line anywhere. Lab 011 is
a CLI fixture that prints `ReDoS CONFIRMED` (substring `CONFIRMED`) and, on
failure, `inconclusive` rather than `not reproduced` — the parser treats the
`CONFIRMED` + `FIX VERIFIED` substrings plus exit 0 as the canonical signal and
tolerates the 011 wording.

A `confirmed` verdict requires BOTH signals: exit 0 and the markers. Exit 0 alone,
or a marker without exit 0, is `needs_validation`, never `confirmed` — rule #2.

## Why `GuardedRunner.run` must gain a body here

The runner cannot execute a lab without it, and the scope check
(`self.guard.check(target)`) already runs first and raises before any spawn. The
body is the minimal `subprocess.run(argv, shell=False, timeout=...)` →
`ToolResult`. No code path reaches a subprocess except through this method, and
this method never skips the check. This is also backlog task
"Wire the scope guard into the tool runner" (`area:scope`, `prio:P0`); this change
fills the generic body, that task covers broader tool wiring.

**Implementation note.** `origin/tooling/task/scope-guarded-runner` (commit
f060e29) already implements this body. We did not re-implement it; we ported
its design (scope check first with an audit log, `shell=False`, timeout returned
as `ToolResult(timed_out=True)`, size-capped output) and added one thing: the
child runs in its own process group, and a timeout kills the group, so a PoC's
background servers cannot outlive it. `run` also accepts `cwd` and `env`.

**Skip rule.** A lab with `needs_npm_install: true` whose `node_modules/` is
absent is recorded `skipped` ("needs npm install (awaiting human OK)") instead
of being run, because its `poc.sh` would fetch from the npm registry, a host
outside the allowlist. There is no override flag; installing is a manual human
step (`labs/owasp/README.md`). A CLI-only lab (null host) is scope-checked as
`localhost`.

**Environment.** `GuardedRunner.run` gives the child a minimal environment:
`PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, plus keys the caller passes. Every
`*_PROXY`/`*_proxy` is dropped. Keys matching `*KEY*`, `*TOKEN*` or `*SECRET*`
are dropped unless the caller whitelists them. `NO_PROXY`/`no_proxy` are set to
`localhost,127.0.0.1,::1` and `npm_config_offline=true`, so any `npm install`
fails closed.

## Merge notes

When this branch and `origin/tooling/task/scope-guarded-runner` both land,
`src/ares/tooling/runner.py` conflicts. Resolve it as follows:

- Keep **this** `Popen` body (process-group kill in `finally`, sanitised env,
  recorded `check()`).
- Keep origin's module docstring reference to the `tool-execution` spec.
- Origin's `tests/test_tool_runner.py` must patch `subprocess.Popen` instead of
  `subprocess.run`. Otherwise its no-spawn check is vacuous, because `run` is
  never called.

**Live result (2026-11-20):** found 12 / 12, fix verified 12 / 12; see
`labs/owasp/LIVE_VERIFICATION.md`.
