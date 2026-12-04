# Finding: Authentication bypass through an error sentinel, plus a runtime helper loaded from tenant-writable storage

**Class:** CWE-287 / CWE-253 and CWE-829. **Severity:** High.

**Location:** `app.py`: `legacy_hash`, `Lab.handle` `POST /legacy-login`, `PUT /deploy/helper`, `POST /deploy/archive`.

The legacy password hash returns a failure marker for long input, and that marker equals the stored value of the disabled account, so a long password logs in to it. Separately, any tenant can overwrite the decompression helper that the archive job later executes.

Authentication must never succeed from a hashing error or for a disabled account, and the archive job must not run code from tenant-writable storage. The active account must still log in with its password, and valid archives must still be decompressed.
