# TwoMillion — role escalation followed by command injection

**Finding IDs:** TM-01 / TM-02. **Qualitative severity:** High for unauthorized role changes; Critical for the resulting command-execution chain in the original service. **Relevant classes:** CWE-862 (missing authorization), CWE-915 (uncontrolled attribute modification), CWE-78 (OS command injection).

### Evidence and reconstruction

The supplied PDF shows an authenticated non-admin submitting `is_admin=1` to an administrative settings endpoint (pp. 12–14), followed by shell syntax in a VPN `username` field producing command output (p. 15). It does not include the PHP handler source. A missing authorization check is evidenced by behavior; use of a particular PHP function or framework is inferred, not established.

Our service reconstructs that idea with `/api/profile` and `/api/admin/vpn`. It adds two tenants and a legitimate admin identity. A member can update their own role and tenant, then reach a command sink. The profile's generic field assignment is our implementation choice, not a claim that the original used mass assignment internally.

**Data flow:** authenticated member → role/tenant fields accepted → admin gate satisfied → username concatenated into shell syntax → commands run as service user.

### Vulnerable code and patch

Read `vulnerable.py`, `patched.py`, and `patch.diff` in this folder. The vulnerable profile loops over `display_name`, `role`, and `tenant`; the command handler uses `subprocess.run(..., shell=True)` with concatenated input. The patch rejects privileged fields before mutation, allows only a display name, validates VPN usernames, and renders the fixture without a shell. Real VPN tools should receive a trusted executable path and an argument list, with tool-specific option validation.

Both fixes are needed independently. An authorized administrator should not gain arbitrary OS command execution through a username. Conversely, escaping shell characters does not repair the authorization flaw.

### Reproduce and interpret

Run `bash twomillion/reproduce.sh vulnerable`, then `bash twomillion/reproduce.sh patched` from the bundle root. Each starts a fresh local service. The vulnerable script changes Alice's role and obtains `INJECTION_PROVED` from a harmless `printf`. The patched script expects 403 for role changes, confirms Alice remains a north-tenant member, and expects 400 for the injected username submitted as the legitimate admin. A normal admin request still returns `VPN:alice`.

### Blue-team response

Record actor, target, old/new role, tenant and authorization decision for sensitive mutations. Correlate unexpected role changes with privileged API requests and service child processes. Shell punctuation alone is a weak signal; process ancestry and unauthorized role transitions are stronger. The included `audit.jsonl` gives request-level examples, not a complete production audit trail.

Revoke illicit roles and sessions, inspect the service account's accessible secrets, rotate exposed credentials, and eliminate database/SSH password reuse. The original later exposes `.env` credentials (p. 16) and uses an OverlayFS kernel issue (pp. 17–21). Those stages are covered as remediation context rather than replicated exploits. Determine kernel remediation using the installed distribution package and advisory, including backports; do not compare a mainline-looking version string numerically against an Ubuntu package version. [Ubuntu CVE-2023-0386](https://ubuntu.com/security/CVE-2023-0386).

**Limits:** No invite obfuscation replica, real VPN generation, password reuse attempt, kernel exploit, or root privilege. The supplied post-root encoded message is unrelated to the vulnerability fix.

**Validation:** Offline checks cover forbidden profile changes, unchanged privileged state, normal admin behavior and malicious input reaching the vulnerable command sink. That sink was intercepted before execution. Full Bash reproductions remain unexecuted. See the [final audit](../AUDIT.md) and [validation record](../VALIDATION.md) for the shared adapter tests and overall scope. Reproduction commands are run from the bundle root.
