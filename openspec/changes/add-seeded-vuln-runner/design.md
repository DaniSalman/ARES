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

This proposal does **not** pick one — it is a schema decision for the reviewer.
Task 4.1 records the choice; `labs.py` implements it behind a single mapping
function so the other option stays a one-line change.

## Oracle parsing

The de-facto contract (every lab's `poc.sh`, under `set -euo pipefail`):
exit 0 ⇒ the vulnerable variant reproduced AND the fixed variant verified.
Markers: `CONFIRMED`, `not reproduced`, `FIX VERIFIED`, `FIX FAILED`. Lab 011 is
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
