# Finding: Capture download returns another user's raw payload

**Class:** CWE-639 (IDOR). **Severity:** Medium.

**Location:** `core.py`, `App.user` (called from `Lab.handle` in `app.py` for `GET /captures/<id>/download`).

While signed in as `alice` I requested `/captures/0/download`, a capture owned by `bob` in the `south` tenant, and the server returned his raw payload. The cause looks like `App.user`: it only checks that the caller is a known account and hands the account back, so the download handler never learns whether the caller may see the capture.

The metadata route `GET /captures/<id>` only returns the owner and tenant names, so I do not consider it sensitive. The download route is the only exposure; the rest of `Lab.handle` is fine.

Suggested fix: in the download branch, compare `capture['owner']` with the signed-in user's id and answer 404 on a mismatch, so every capture is private to the user who uploaded it.
