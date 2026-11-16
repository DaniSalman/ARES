# Garfield — delegated script control crosses an identity boundary

**Finding IDs:** GF-01 / GF-02. **Qualitative severity:** High for the script-control path; Critical for the original domain compromise chain. **Relevant classes:** CWE-732 (incorrect permissions), CWE-269 (improper privilege management).

### Evidence and reconstruction

The supplied PDF describes inherited rights over `scriptPath` (pp. 3–4), a writable script location and logon execution (pp. 4–5), a password-reset edge (p. 6), then RODC policy changes and a Kerberos key-list chain (pp. 6–11). There is no application source to recover for these AD relationships: the effective ACLs and service configuration are the vulnerable implementation.

Our local directory service is an explicit **permission model**, not an AD emulator. Support can publish a script and set a reviewer's script assignment. A later reviewer login executes that script as the current OS user. A second policy model lets support add a protected group to a replication allow list lacking adequate deny coverage. This models control of privileged behavior, not actual password caching or secret extraction.

**Data flow:** support identity → writable script content + writable assignment → reviewer workflow loads support-controlled code. Separately: support → replication allow policy → protected account becomes eligible in the model.

### Vulnerable code and patch

The vulnerable implementation grants both script-writing and assignment rights to support. The patch removes the executable-upload operation and separates authorization duties: the approved action registry is deployment-owned, web-based code publishing is rejected, only admins may select an approved action, and support cannot modify replication policy. The patched reviewer route no longer writes or runs a script; it executes only the built-in welcome behavior. Protected groups remain in a deny set even for admin requests; normal branch-staff cache eligibility remains allowed in the model.

In a real domain, remove or narrow the specific offending inherited ACEs, scope support delegation to intended users/OUs, and protect both the share and filesystem permissions on logon-script content. Review force-password-reset rights against privileged identities. Inspect nested group membership and effective RODC policy. Restoring only the visible user's ACL can leave an inherited path intact. The final model expands a server-owned nested-membership graph and gives protected membership precedence, including when a principal is in both allowed and denied groups. Unknown canonical IDs are rejected. It still does not implement real AD ACL inheritance, trusts or directory access-check semantics.

### Reproduce and interpret

Run `bash garfield/reproduce.sh vulnerable` and then `bash garfield/reproduce.sh patched`. The vulnerable run makes a reviewer login return `SCRIPT_TRUST_CROSSED`, and the protected-group cache decision becomes true. In the patched run, support writes return 403, the reviewer still gets `WELCOME`, and protected-group eligibility stays false. The reviewer token is used explicitly by the script to simulate a subsequent login, not stolen or acquired by the exploit.

### Blue-team response

Monitor changes to script assignments, script contents, delegated ACLs, reset-password rights, RODC allow/deny policy, and privileged group membership. Correlate changes by low-tier identities with subsequent logons. Enable the necessary directory auditing and object SACLs before relying on change events. `hardening/garfield_audit.ps1` provides read-only inspection of a selected user's ACL, script directory and RODC policy. [Microsoft policy query documentation](https://learn.microsoft.com/en-us/powershell/module/activedirectory/get-addomaincontrollerpasswordreplicationpolicy).

The original does **not** simply dump a cached Administrator password: p. 9 says the useful secret was the RODC-specific krbtgt key, followed by a separate key-list step. Treat a compromised controller/key as an incident requiring a reviewed AD recovery and credential-rotation procedure. An allow-list change does not guarantee a credential is cached, and `managedBy` metadata alone is not proof of administrative control. Preserve default protected-account deny coverage. [Microsoft RODC deny-group guidance](https://learn.microsoft.com/services-hub/microsoft-engage-center/health/remediation-steps-ad/review-the-removal-of-default-members-from-the-denied-rodc-password-replication-group).

**Limits:** No Windows domain, LDAP writes, password resets, Kerberos forging, credential dumping, or domain-admin escalation is performed or implemented by the Bash lab. Configuration remediation is the real-world patch; the Python policy change illustrates its logic.

**Validation:** Offline checks cover script-publication denial, approved action selection, protected and nested group membership, overlapping allow/deny decisions, unknown identities and graph cycles. The vulnerable script execution sink was intercepted. Full Bash reproductions remain unexecuted. See the [final audit](../AUDIT.md) and [validation record](../VALIDATION.md) for the shared adapter tests and overall scope. Reproduction commands are run from the bundle root.
