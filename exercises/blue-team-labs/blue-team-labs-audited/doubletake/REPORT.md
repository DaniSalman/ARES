# DoubleTake — error values become credentials; untrusted helpers become daemon code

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

**Validation:** Offline checks cover active, disabled, unknown and renamed accounts; valid long passwords; malformed records; verifier failures; and bounded in-process decompression. The vulnerable helper execution sink was intercepted. Full Bash reproductions remain unexecuted. See the [final audit](../AUDIT.md) and [validation record](../VALIDATION.md) for the shared adapter tests and overall scope. Reproduction commands are run from the bundle root.
