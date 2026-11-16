# Cap — capture IDs bypass ownership; interpreter capabilities magnify impact

**Finding IDs:** CP-01 / CP-02. **Qualitative severity:** High for cross-user capture exposure; Critical for arbitrary local code under an interpreter that can assume UID 0. **Relevant classes:** CWE-639 (authorization bypass via user-controlled key), CWE-250 (unnecessary privileges).

### Evidence and reconstruction

The supplied PDF shows sequential capture URLs and access to capture zero (p. 3), FTP credentials visible inside that capture and valid for SSH (p. 4), then Python file capabilities including `cap_setuid` (pp. 4–5). The PDF identifies Gunicorn, but does not establish Flask. The web application source is not provided, so our handler is reconstructed from the observed object-access behavior.

The lab adds two tenants, an owner, another user in the same tenant, and a tenant admin. Metadata and download are separate routes. Both vulnerable routes accept any authenticated identity and directly retrieve by ID. Synthetic capture text substitutes for packet data; the only password-like value is `SYNTHETIC_ONLY`.

**Data flow:** caller-supplied capture ID → unrestricted object lookup → another user's data → potential credential exposure. The host capability issue is a separate deployment boundary, not an IDOR prerequisite.

### Vulnerable code and patch

The patch requires the capture's tenant to match and the actor to be its owner or a same-tenant admin. Missing and unauthorized objects return the same 404. The rule protects metadata and downloads. Random identifiers alone are not authorization, and filtering only the list endpoint leaves direct downloads exposed.

For CP-02, the required patch is operational: remove unnecessary capabilities from general-purpose interpreters and run the web service unprivileged. If packet capture is needed, use a narrowly scoped capture component with only the required capabilities and a constrained interface. `CAP_SETUID` permits UID changes; `CAP_NET_BIND_SERVICE` concerns low-numbered ports and does not grant packet capture. Packet capture commonly involves `CAP_NET_RAW`, with other permissions depending on the exact operation. [Linux capabilities reference](https://www.man7.org/linux/man-pages/man7/capabilities.7.html).

### Reproduce and interpret

Run `bash cap/reproduce.sh vulnerable`, then `bash cap/reproduce.sh patched`. Alice's own capture stays accessible. A different tenant's capture and another same-tenant owner's capture are exposed only by the vulnerable version. Both metadata and download routes are checked. A north-tenant admin can read a north-tenant reviewer's capture but cannot read Bob's south-tenant capture. Missing objects still return 404; anonymous callers return 401.

The script does not add or use Linux capabilities. `hardening/audit_local_linux.sh` separately performs optional read-only inventory of known Python executable capabilities and relevant deployment paths when you choose to run it on Linux.

### Blue-team response

Record actor, object owner/tenant, object ID, route and authorization decision, without logging captured credentials. Investigate rapid sequential reads, cross-tenant access and successful downloads lacking an authorization decision. Sequential access alone is not proof of abuse; authorized analysts may browse many captures. The included request audit lacks owner/tenant fields and is intentionally a starting point.

Revoke exposed credentials, eliminate FTP plaintext login and credential reuse, restrict capture retention, and inspect file-capability changes. Permission fixes do not undo previous disclosures. The original writeup speculates about why Python was granted capabilities; that motivation is not proven by the file-capability output.

**Limits:** No packet capture, Wireshark parsing, FTP/SSH login, capability installation, UID switching or root shell. CP-01 is runnable application code; CP-02 is a configuration finding with defensive inventory/remediation guidance.

**Validation:** Offline checks cover both metadata and download routes across owners, other members, same-tenant admins, other tenants, anonymous callers and missing objects. Full Bash reproductions remain unexecuted. See the [final audit](../AUDIT.md) and [validation record](../VALIDATION.md) for the shared adapter tests and overall scope. Reproduction commands are run from the bundle root.
