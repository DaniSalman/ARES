# Security lint triage

Tool: Ruff 0.12.0, selected E9, F, B and S rules. Full machine-readable results: `ruff.json`. No E9/F/B findings remain. All 12 security warnings are retained and reviewed below; none is silently suppressed. The lint command returns nonzero for these documented findings.

| Location | Rule | Review disposition |
|---|---|---|
| `twomillion/vulnerable.py` | S602 | Real, deliberately vulnerable shell interpolation. The review intercepts this sink; the patched route has no subprocess. |
| `odori/archiver_vulnerable_original.py` | S603 | Original vulnerable helper runs an external archiver; it was not executed. Also has premature deletion after Popen. |
| `shared/core.py` | S603 | Interpreter hook deliberately supports vulnerable labs only; no patched web handler calls it. It is blocked/intercepted in behavioral review. |
| `odori/patched.py` | S102 | Intentional compile/exec of the exact digest-verified source. Owner/type/permission and size checks precede digest verification. Safe only while the digest, loader, runtime, trusted parents and dependencies remain protected; this one helper is import-free. |
| `tests/check_security.py` | S102 | Reviewed fixture sources, the real adapter with a fake listener, and selected in-memory mutants/read-only verification snippets load under command/network blockers; never externally supplied code. |
| `tests/check_security.py` | S108 | `/tmp/payload.py` is a string submitted to an expected-denial test, not a file created or executed there. |
| `tests/check_static.py` | S603/S607 | Fixed `bash -n <local-file>` argv for syntax parsing, with no shell interpolation or script execution. Assumes a trusted local Bash in PATH. |

A scanner flag is not automatically a vulnerability, and absence of a flag is not proof of safety. The authorization and helper-origin issues require data-flow/policy reasoning in addition to lint.
