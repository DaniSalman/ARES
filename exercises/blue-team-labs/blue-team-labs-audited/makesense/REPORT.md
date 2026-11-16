# MakeSense — untrusted transcript reaches HTML and an executable export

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

**Validation:** Offline checks cover HTML encoding with a parser, owner-only plain-text exports, absent interpreter routes, storage limits and isolation of vulnerable export files. Browser JavaScript and exported code were not executed. Full Bash reproductions remain unexecuted. See the [final audit](../AUDIT.md) and [validation record](../VALIDATION.md) for the shared adapter tests and overall scope. Reproduction commands are run from the bundle root.
