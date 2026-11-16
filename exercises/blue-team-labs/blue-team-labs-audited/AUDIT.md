# Final security recheck and source review

## Verdict

All concrete code and verification issues identified in this review were corrected in the teaching package, with corresponding regression checks. The six patched examples now enforce their stated invariants rather than merely blocking the demonstrated payload. This is a scoped assessment of the reconstructed code, not a claim that the original HTB systems or a production deployment have been fully repaired.

The source is now documented at module and function level. Start with [SOURCE_GUIDE.md](SOURCE_GUIDE.md) for a reading order, request flow and explanation of each trust boundary.

## Changes made in the final pass

| Area | Correction and evidence |
|---|---|
| Garfield | Removed interpreter execution from the patched reviewer path. Added immutable approved actions, transitive server-owned group membership, cycle handling, unknown-ID rejection and deny precedence. Nested, overlapping and already-allowed protected membership cases are tested. |
| Odori | Added pinned-directory source access, no-follow opens, metadata checks, source size limits and permission/symlink rejection before digest verification. The same verified bytes are compiled without consulting a helper cache. |
| MakeSense | Added aggregate submission/export limits and explicit UTF-8 storage. Isolated deliberately vulnerable exports from harness control files and other users' files without removing their intended execution flaw. |
| DoubleTake | Added verifier-local type/byte limits as well as request validation. A valid 300-byte password still verifies, demonstrating that the fix is not a long-password blacklist. Account-state and verifier-error checks remain independent. |
| Shared HTTP adapter | Added bounded request budgeting and log retention, explicit body completeness checks, rejection of duplicate lengths/chunked framing, duplicate JSON keys/nonstandard constants, oversized/invalid request targets and invalid Unicode. Actual adapter/bootstrap code is checked with a fake listener and memory streams. |
| Bash proofs | Kept optimization-independent checks and exact command output checks; added nested-group cases, required scrypt support, and retained rotated evidence logs. No proof script was executed. |
| Documentation | Corrected unsupported Flask attribution, distinguished modeled cache eligibility from actual caching, softened an unsupported disclosure-date inference, synchronized the combined and individual reports, and documented runtime limits. |

Earlier fixes are retained: role mutation is blocked before state changes; shell execution is absent in the patched VPN route; capture authorization protects both routes; transcripts are encoded at the HTML sink; exports are private, non-executable data; authentication uses server-owned credential records; decompression does not run tenant helpers. The earlier audit is preserved in `review/initial-audit.md` as historical context.

## Assessment by lab

| Lab | Final conclusion | Boundary of that conclusion |
|---|---|---|
| TwoMillion | The modeled role-escalation and command-injection causes are removed. | Real VPN issuance, credential reuse and kernel remediation are not implemented. |
| Cap | The modeled IDOR is closed for metadata and download using tenant AND owner/admin policy. | Host interpreter capabilities still require actual OS remediation. |
| MakeSense | The modeled HTML and executable-export sinks are repaired; fixture storage is bounded. | No live browser, OCR, WordPress/PHP or privileged worker was validated. |
| DoubleTake | Sentinel confusion is removed; account state is separate; helper-origin execution is absent from the decoder. | No real SSH transport, musl salt/cache interaction, session issuance or Docker daemon was exercised. |
| Garfield | Executable publication is removed, and nested policy evaluation fails closed with deny precedence. | The model is still not AD ACL inheritance, cross-domain trusts, RODC caching or Kerberos. |
| Odori | The specific helper path rejects unsafe metadata and unverified source and bypasses cached bytecode. | Loader/digest/runtime/parents remain trusted deployment inputs; this is not whole-system integrity or automatic permission repair. |

A short authorization condition can be the correct fix when it is based on trusted records and applied at every sensitive route. The important distinction is a general security rule versus a check for one known payload. The documented fixes include both policy enforcement and removal of unnecessary execution paths.

## Evidence actually obtained

- 19 Python sources parsed against Python 3.10 grammar and compiled at optimization levels 0 and 2.
- 9 Bash scripts passed Bash parsing and ShellCheck 0.11.0; 15 embedded Python chunks parsed/compiled.
- Ruff 0.12.0 reports no E9/F/B findings. Security warnings are retained and explained in [lint triage](review/lint-triage.md).
- 32 offline test methods with 259 parameterized subtest cases passed on CPython 3.13.7, both normally and under `-O`.
- All six selected in-memory weakened patch variants were detected.
- Real server bootstrap, bearer-token mapping, JSON response/error handling, audit records and timeout setup were exercised using a fake listener and in-memory streams. No socket was opened.
- Original ZIP/file manifest and the six source-PDF fingerprints were checked before changes. Current diffs, document links, report formats, manifest and ZIP integrity were regenerated/checked afterward.

The test suite loads reviewed local code, blocks or intercepts external process/network calls, and uses temporary files. It executes the original digest-verified benign Odori helper, but never poisoned bytecode. Some vulnerable handler paths are exercised in memory to show reachability; their command/interpreter sinks are stopped before execution. The instrumentation is not an OS sandbox for arbitrary hostile code.

## Accuracy of the source reports

Source-page references retain the 1-based numbering of the supplied trimmed PDFs. Reconstructed behavior is distinguished from actual source transcription. Key upstream release/advisory and Firefox-storage references were rechecked; their citations remain next to the relevant claims in [REPORT.md](REPORT.md).

The Cap PDF identifies Gunicorn, not a confirmed Flask implementation. Garfield's local model makes eligibility decisions; it does not cache credentials. OpenSSH's November 2026 release/advisory date does not by itself settle the writeup's separate October disclosure claim. Odori's cache-poisoning script is a proposed reproduction path, not an observed exploit result from this review.

The original `assert` and reflected-marker proof weaknesses remain documented by the observed read-only checks in `review/checker-regressions.json`. Those are test-quality findings, not claims that the patched applications themselves were bypassed.

## Remaining scope and deployment assumptions

No live HTTP integration, browser execution, AD/SSH/Docker/kernel operation, privileged process or reproduction Bash script was run. The supplemental archiver, service/SSH configuration and PowerShell audit examples were not deployed. The six application fixtures still use synthetic identities and temporary state, not production identity or persistence systems.

The local HTTP harness has an inactivity timeout and bounded resources; it is not a production server with a total request deadline, TLS, distributed rate limits or durable audit storage. The source guide makes that boundary explicit. Vulnerable variants deliberately execute code as the current user if invoked; loopback binding and temporary files do not confine arbitrary payloads.

The remaining platform assumptions require a real authorized deployment to verify. They are not replaced with invented success claims or cosmetic `if` statements.

## Re-running the final offline review

```bash
python3 -E -B tests/check_static.py --json review/static.json
python3 -E -B tests/check_security.py --json review/behavior.json
python3 -E -B -O tests/check_security.py --json review/behavior-optimized.json
```

Results are stored under `review/`. The separate user-invoked reproductions write under `evidence/` when run. The original first package remains unchanged; this audited package contains the corrected source, current diffs and full review evidence.
