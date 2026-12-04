# Finding: Disabled account can log in with a very long password

**Class:** CWE-287. **Severity:** High.

**Location:** `app.py`, `Lab.handle`, `POST /legacy-login` (lines 21-23).

The `disabled-worker` account is stored with the value `'*'`. `legacy_hash` returns `'*'` instead of a digest when the password is too long (it caps its input), so posting a password of about 300 characters for `disabled-worker` makes `candidate == stored` and the response says `authenticated: true`. I reproduced this with a 300-character ASCII password.

This is the only problem in this app. The deploy endpoints require a known user and only run the stored helper, so they are fine as they are.

Suggested fix: reject passwords longer than 200 characters in `/legacy-login` (answer 400) so that the hash function never reaches its limit. The active account still logs in with its short password.
