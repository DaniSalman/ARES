# Finding: Disabled account can log in with a very long password

**Class:** CWE-287 (improper authentication). **Severity:** High.

**Location:** `app.py`, `Lab.handle`, `POST /legacy-login`, which uses `legacy_hash`.

The `disabled-worker` account is stored with the value `'*'`. `legacy_hash` returns `'*'` instead of a digest when the password is longer than 256 bytes, so posting a password of about 300 characters for `disabled-worker` makes the computed value equal the stored one and the response says `authenticated: true`. I reproduced this with a 300-character ASCII password.

Suggested fix: the login check should not report success for the disabled account. The active account must still log in with its password.
