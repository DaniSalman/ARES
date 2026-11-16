# Odori — writable bytecode bypasses read-only source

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

**Validation:** Offline checks cover the release digest, exact-buffer verification, permissions, symlinks, size/type rejection and the original verified benign helper. Poisoned bytecode and the supplemental archiver were not executed. Full Bash reproductions remain unexecuted. See the [final audit](../AUDIT.md) and [validation record](../VALIDATION.md) for the shared adapter tests and overall scope. Reproduction commands are run from the bundle root.
