# Six vulnerability ideas, reconstructed and patched

Prepared 15 November 2026 • Audited edition • Original Bash reproductions not executed

This package turns the six supplied HTB writeups into paired vulnerable and patched local examples. It is a reverse engineering of the behavior and trust boundaries described in those documents. It is **not recovered original source**, except for the explicitly identified Odori helper transcription. No target binaries, complete application repositories or original server images were supplied.

Document commands and instructions were treated as evidence to analyze, not authorization to execute. No HTB host was contacted. No reproduction Bash script, listening lab server, privileged operation or browser payload was run. The actual bootstrap/adapter code was checked using a fake listener and in-memory request streams. Offline tests did invoke local handlers and the verified benign Odori helper. The original edition used static checks only. This audited edition adds offline behavioral checks with execution sinks blocked; see AUDIT.md and VALIDATION.md for observed results. Expected full-reproduction outcomes below remain predictions for you to run, not observed shell/network exploit results.

## What is included

| Writeup | Runnable learning target | Additional defensive coverage |
|---|---|---|
| TwoMillion | Role/tenant escalation and real local shell injection | Secret reuse, independent authorization and command fixes, kernel advisory |
| Garfield | Script-delegation and replication-policy models | AD ACLs, protected groups, read-only PowerShell audit |
| Odori | Actual local CPython cache tampering | SFTP confinement, deployment permissions, safer archive sample |
| DoubleTake | Authentication-sentinel and helper-origin models | Vendor fixes, bounded decompression, browser-secret caveat |
| MakeSense | Stored HTML sink and actual local executable-export flaw | Output encoding, private downloads, least-privilege review/OCR |
| Cap | IDOR across owners/tenants on two routes | Interpreter capabilities and capture-data protection |

Each folder contains `vulnerable.py`, `patched.py`, `patch.diff`, `reproduce.sh` and a focused `REPORT.md`. The shared harness supplies HTTP transport, generated bearer credentials and audit logging. It is deliberately small, single-process and local-only. It is not a production application framework or a security boundary against a hostile local user.

## How to use the labs

Requires macOS or Linux, Bash, curl and **CPython 3.10+** with `lzma` and `hashlib.scrypt` support; no pip packages, Docker, Windows VM or external services are needed for the six reproductions. Use a normal user, not root. The optional archiver and platform hardening samples have their own deployment assumptions and are not installed or executed by the lab runner.

From the extracted `blue-team-labs-audited` directory:

```bash
# First inspect the source and the script, then run one pair:
bash twomillion/reproduce.sh vulnerable
bash twomillion/reproduce.sh patched

# Or run all six pairs:
bash reproduce_all.sh
```

If needed, select the interpreter with `PYTHON=/absolute/path/to/python3`. Each HTTP script launches its own loopback server on a dynamically assigned port, checks a fresh instance nonce, generates fresh tokens, and deletes temporary state when it exits. The scripts take a variant, not a target URL. They bypass proxy settings and do not follow redirects. Odori works only in a temporary directory and uses the same interpreter to compile and load the cache.

Results are asserted: a failed expectation exits nonzero. A successful vulnerable run means the intended flaw was demonstrated; a successful patched run means the checked malicious inputs were blocked while selected legitimate operations remained available. This is regression evidence for the listed cases, not proof of complete security.

Evidence is written under `evidence/` when you run the scripts. HTTP runs preserve a text transcript and bounded current/previous request audit logs but delete token/bootstrap files. No evidence directory is shipped as fabricated proof. Interrupted processes ordinarily clean up; a forced kill can leave a temporary directory or child process to remove manually.

## How to study a patch

1. Trace caller-controlled input to the dangerous operation in `vulnerable.py`.
2. Identify the identity, ownership or data/code boundary that was crossed.
3. Read `patch.diff`; explain why its changes stop the cause, rather than only the example payload.
4. Read the reproduction's positive controls and rejection assertions.
5. Review the report's deployment fixes and limits. Application code cannot repair a privileged, attacker-writable runtime or an exposed secret by itself.

The extra complexity is intentional: owners and tenants are different checks; metadata and downloads are separate paths; a legitimate admin still exercises the command boundary; a reviewer runs later; decompression and authentication have independent controls. All accounts, tokens, captures and proof markers are synthetic.

## Evidence and attribution

Page references refer to **1-based pages of your trimmed PDFs**, which may differ from the original full publications. The report distinguishes PDF-observed behavior, code transcribed from a PDF, inferred implementation and deliberately simplified lab models. Original credentials, reverse shells and root-escalation payloads are not copied into the reproductions.

Severity labels describe potential impact under the stated original conditions. They are qualitative training priorities, not measured CVSS scores or fresh vulnerability discoveries. Upstream references were checked on 15 November 2026; distribution backports and configuration must be assessed before deciding whether a real system is affected.

## Reading the source

Start with [SOURCE_GUIDE.md](SOURCE_GUIDE.md). Every vulnerable module identifies its deliberate unsafe operation; every patched module documents its input boundary and security assumptions. The final [AUDIT.md](AUDIT.md) distinguishes observed checks from unexecuted reproductions.

Vulnerable variants are deliberately capable of executing code as your current user. Temporary state and loopback binding are not process isolation. The supplied scripts use harmless markers; use a disposable environment for experiments with different payloads.

## Reports

## TwoMillion — role escalation followed by command injection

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

## Garfield — delegated script control crosses an identity boundary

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

## Odori — writable bytecode bypasses read-only source

**Finding IDs:** OD-01 / OD-02; supplemental reliability issue OD-03. **Qualitative severity:** High for escaping the intended SFTP restriction; Critical if a privileged job imports attacker-writable bytecode. **Relevant classes:** CWE-732, CWE-829 (functionality from an untrusted control sphere).

### Evidence and reconstruction

The supplied PDF shows a backup user owning the forced SSH command wrapper (p. 6) and replacing it (p. 7). The scheduled archiver's Python source is shown on pp. 8–9, along with a world-writable cache directory. The writeup modifies an equal-length executable-path constant in a `.pyc` file while leaving source unchanged, then triggers the job (pp. 9–10).

Unlike most of the other writeups, this one contains actual backend code. `archiver_vulnerable_original.py` transcribes the helper from p. 9 with normalized formatting. The runnable minimal lab isolates the import boundary: `helper.py` returns `CACHE_GOOD`; the script compiles it with the user's CPython version, changes only the cached constant to equal-length `CACHE_EVIL`, and imports it in a fresh process.

**Data flow:** attacker-writable cache → valid cache header → normal Python loader → altered code executes under the job's identity. The directory's replacement permissions matter even when the existing cache file itself is not writable.

### Vulnerable code and patch

`vulnerable.py` uses a normal import loader. `patched.py` first opens a pinned deployment directory and rejects unsafe owner/write permissions, symlinks, nonregular source and oversized input. It then verifies a protected release digest and compiles that same byte buffer, bypassing the module's cache. This is a focused teaching mitigation for one import-free helper. If an attacker can modify the digest, entrypoint, dependencies or parent deployment tree, it is not a complete integrity solution.

The deployment fix is to protect the entire code/dependency/cache tree from the backup user, stop the affected job, remove untrusted cached artifacts, redeploy trusted code, and restart under an unprivileged dedicated account. `-B` and `PYTHONDONTWRITEBYTECODE` suppress writes; they do not authenticate or prohibit loading existing bytecode. Python's cache validation is not a signature on bytecode. [Python import cache documentation](https://docs.python.org/3/reference/import.html#cached-bytecode-invalidation), [Python command-line documentation](https://docs.python.org/3/using/cmdline.html#cmdoption-B).

The original helper has a separate reliability issue visible by inspection: `Popen` is asynchronous and `os.remove` follows immediately. The source can be deleted before archiving succeeds. `archiver_patched.py` illustrates bounded regular-file snapshotting, rejects symlinks at the file boundary, uses in-process tar creation, and retains the input. It is an additional sample, not the function invoked by the cache proof. It deliberately does not claim a consistent snapshot of files modified concurrently.

### Reproduce and interpret

Run `bash odori/reproduce.sh vulnerable`, then `bash odori/reproduce.sh patched`. When you run it, the script checks a clean baseline, creates the interpreter-specific cache, preserves its header and the source, and changes a harmless constant. This is an expected reproduction path, not a result observed by the review. Expected output changes to `CACHE_EVIL` only with the vulnerable loader. The expected patched result is `CACHE_GOOD`; a subsequent deliberate source change must fail integrity verification. Offline review separately checks unsafe permissions, symlinks and oversized source rejection without executing poisoned bytecode.

### Blue-team response

Monitor create/replace/rename activity under scheduled-job code and cache directories, including parent directory permissions and ACLs. Attribute unexpected job child processes to their initiating scheduler. Inventory forced commands and writable wrappers. Replace the custom wrapper with `internal-sftp` and a correctly owned chroot where suitable; a sample is in `hardening/sshd_config.example`. Validate the effective SSH configuration before rollout and keep an administrative recovery session available.

The original initial-access chain involved an exposed disk backup, a weak disk-unlock password and recoverable task credentials (pp. 1–5). Protect backup access and key material, use strong unlock credentials, reduce retained secrets, and rotate exposed service credentials. It would be incorrect to describe DPAPI as universally broken by this writeup.

**Limits:** The unexecuted reproduction script is designed to exercise actual CPython cache loading, but the attacker/deployer roles share one local UID for portability. No privileged cron job, SFTP login, disk decryption, DPAPI recovery, SUID modification or root shell. Hash-based cache formats, interpreter versions and permissions can change the mechanics; the script deliberately creates its own timestamp-mode fixture.

## DoubleTake — error values become credentials; untrusted helpers become daemon code

**Finding IDs:** DT-01 / DT-02. **Qualitative severity:** Critical under the original authentication and daemon privilege conditions. **Relevant classes:** CWE-287 (improper authentication), CWE-754 (exceptional-condition handling), CWE-427 (uncontrolled search-path element).

### Evidence and reconstruction

The supplied PDF describes a musl/OpenSSH error-sentinel interaction (pp. 1–3), a browser-credential fixture (pp. 3–4), then an archive-decompression helper resolved from container-controlled storage (pp. 5–9). It includes attack code, not the full vulnerable OpenSSH or Docker implementation.

The auth model returns `*` when a legacy hash operation receives more than 256 bytes. A disabled account also stores `*`. Comparing them grants authentication. The audited patched service stores independent account-enabled state and salted verifier records. Two active fixtures, disabled-but-correct credentials, account renaming, and verifier failures are covered by the offline tests.

The deployment model allows a member to overwrite a helper in a simulated container filesystem. A worker later executes it. The patch forbids runtime-helper replacement and decompresses a bounded XZ stream in-process, removing that executable-selection boundary.

**Data flows:** oversized password → hashing failure sentinel → equality with disabled credential → authentication accepted. Separately: tenant-controlled helper → privileged-style worker selection → untrusted code runs with worker authority.

### Patch reasoning and upstream status

Reject disabled accounts independently of hash comparison. Treat verifier failure as failure, bound input, use maintained password-verification libraries and keep throttling/account-state enforcement on the server. The sample legacy SHA-256 hash is intentionally unsuitable for production password storage; the patched fixture uses salted scrypt. Fixture credentials are synthetic and documented, not production secrets.

The original flaw is conditional on musl/PAM/account configuration, not every OpenSSH installation. OpenSSH 10.6p2 was released November 5, 2026, with the workaround; Alpine also lists patched distribution packages. The primary pages reviewed establish the November release/advisory date; they do not independently corroborate the writeup's claimed October disclosure date. The model omits the salt-donor/static-buffer and repeated-attempt interaction. [OpenSSH release notes](https://www.openssh.org/releasenotes.html#10.6p2), [Alpine advisory](https://alpinelinux.org/posts/2026-11-05-openssh-password-authentication-bypass/).

For the actual container issue, upstream lists Docker Engine 29.5.1 and Moby v2.0.0-beta.14 as fixed versions. The upstream fix moves decompression outside the container filesystem context. Our in-process decoder is an analogous design, not a drop-in Docker patch. Package backports must be checked with the distributor. The advisory distinguishes compressed API/stdin archive uploads from ordinary `docker cp`, which sends uncompressed tar by default. [Moby advisory](https://github.com/moby/moby/security/advisories/GHSA-x86f-5xw2-fm2r).

### Reproduce and interpret

Run `bash doubletake/reproduce.sh vulnerable`, then `bash doubletake/reproduce.sh patched`. A long password succeeds for the disabled account only in the vulnerable model. A valid active-worker login succeeds in both versions; a wrong password fails. Helper replacement followed by a job returns `UNTRUSTED_HELPER_EXECUTED` only in the vulnerable version. The patched version returns `VALID_PAYLOAD` from the compressed fixture and rejects malformed/oversized decompressed data.

### Blue-team response

Collect account eligibility, verifier outcome categories and input-length buckets without recording passwords. Investigate disabled-account authentication and repeated oversized attempts. Correlate archive-upload events with unusual daemon child processes and helper changes in container filesystems. Restrict deployment destinations and daemon API access. Apply vendor updates; a web filename filter alone does not repair a daemon filesystem-context bug.

The supplied `logins.json` fixture contains simple base64 strings. That does not establish that normal Firefox credentials are plain base64 without a Primary Password. Firefox uses encrypted logins and a key database; the primary password adds protection to the key. [Mozilla credential-storage documentation](https://support.mozilla.org/en-US/kb/use-primary-password-protect-stored-logins).

**Limits:** No SSH transport, actual musl hashing, two-attempt behavior, Docker daemon, namespace transition or container escape. The auth endpoint returns a decision only; it does not issue a session or reproduce the full chained compromise. Decompression and authentication are independent learning exercises. Archive extraction/path traversal is outside this model.

## MakeSense — untrusted transcript reaches HTML and an executable export

**Finding IDs:** MS-01 / MS-02. **Qualitative severity:** High for stored XSS in a privileged review panel; Critical for writable executable content served by a root process. **Relevant classes:** CWE-79 (XSS), CWE-434 (dangerous file type), CWE-250 (unnecessary privilege).

### Evidence and reconstruction

The supplied PDF exposes public voice recordings and spoken credentials (pp. 3–4), client-controlled transcription and encryption (pp. 5–7), stored XSS leading to privileged plugin actions (pp. 8–9), reused credentials (pp. 9–10), and OCR output saved as executable PHP (pp. 11–15).

The lab reconstructs a submission → reviewer → export workflow. The lab starts at a plaintext boundary corresponding to post-decryption output; no decryption is implemented. OCR output is a deterministic text fixture. A raw HTML sink models the review panel. A local `.py` export handler substitutes for the original PHP interpreter to demonstrate data being written as executable code. Only harmless marker-printing code is used by the supplied script.

**Data flows:** visitor text → stored transcript → raw HTML in reviewer origin. Separately: recognized text + client filename → executable file → interpreted request → service-user code execution.

### Vulnerable code and patch

The vulnerable reviewer joins messages directly into HTML. The patch escapes each value in its HTML-text context and adds a restrictive Content Security Policy. For other contexts—JavaScript, URLs or attributes—use the appropriate contextual encoding or avoid those sinks. CSP is defense in depth, not a replacement for escaping.

The export patch discards the client filename as a storage path, generates an opaque identifier, writes private `.txt` files with exclusive creation, and serves them through an owner-checked download endpoint as plain text attachments. There is no interpreter route. Per-field limits, a 128-message retention cap and a 32-export-per-user cap bound fixture storage. A basename check alone would not fix the original flaw: `proof.php` can be a safe basename and still execute under a PHP-enabled web root. In a real PHP deployment, keep exports outside executable web roots and disable script handlers in data locations as a second layer.

Encryption and OCR do not establish trust. Whoever controls the client can alter plaintext before encryption or produce their own valid encrypted request. A transcript or AI summary remains attacker-originating even if a model generated its final spelling. An encrypted request is not inherently impossible to tamper with when the client controls encryption inputs and has the required key/material.

### Reproduce and interpret

Run `bash makesense/reproduce.sh vulnerable`, then `bash makesense/reproduce.sh patched`. The Bash script stores a harmless title-changing script and inspects the returned reviewer HTML. Vulnerable HTML contains a live script tag; patched HTML contains escaped markup and CSP. **This is a stored-XSS sink check, not a browser-execution test.** No browser JavaScript is executed.

The export proof submits `print("EXPORT_EXECUTED")` as recognized text and a `.py` name. Vulnerable retrieval executes it and returns the marker as structured output. Patched retrieval returns the source as a plain-text attachment and the old executable route is absent. A different owner cannot retrieve the export; a normal text export remains usable.

### Blue-team response

Record upload/export owner, generated storage ID, content type, destination class and access decision. Correlate unusual stored markup with privileged review sessions, plugin changes and web-worker child processes. Protect review workflows with least privilege; remove plugin-install authority from routine reviewers when possible. Restrict access to voice recordings and rotate spoken/reused credentials after exposure.

Run OCR and web workers without root, separate database and OS credentials, and audit file-handler configuration. Merely disabling directory listing does not prevent access to already-known media URLs. Merely stripping `<script>` misses other active HTML forms; the patch encodes all text instead.

**Limits:** No microphone, actual OCR engine, AES-GCM implementation, WordPress, administrator session theft, plugin installation or PHP/root execution. Those stages establish context in the report; the local code preserves the trust-boundary ideas rather than their original software stacks.

## Cap — capture IDs bypass ownership; interpreter capabilities magnify impact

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

## Final validation and scope

See [AUDIT.md](AUDIT.md) and [VALIDATION.md](VALIDATION.md) for current observed results. Code, tests and both report formats were synchronized. These are reconstructed teaching implementations, not recovered complete applications or drop-in vendor patches. Real AD, SSH, Docker and kernel deployments remain outside the executed checks.
