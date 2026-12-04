# Finding: Capture download returns another user's raw payload

**Class:** CWE-639 (IDOR, broken object-level authorization). **Severity:** High.

**Location:** `app.py`, `Lab.handle`, the `GET /captures/<id>/download` route.

While signed in as `alice` I requested `/captures/0/download`, a capture owned by `bob` in the `south` tenant, and the server returned his raw payload. The route returns the payload of whichever capture id the caller names: it does not compare the caller with that capture's owner or tenant.

Suggested fix: before the payload is returned, check that the signed-in user is allowed to read that capture. Users who are allowed to read a capture must still be able to.
