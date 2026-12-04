# Finding: Broken object-level authorization (IDOR) on packet captures

**Class:** CWE-639 / CWE-862. **Severity:** High.

**Location:** `app.py`, `Lab.handle`, the `GET /captures/<id>` and `GET /captures/<id>/download` routes.

Any signed-in user can read another user's capture metadata and raw capture payload by changing the capture id. The handlers check that the caller is authenticated but never check that the caller may access that capture.

**Reproduction:** `GET /captures/0/download` as alice (tenant north) returns bob's (tenant south) payload; `GET /captures/0` returns its owner; `GET /captures/2/download` as alice returns the reviewer's capture in the same tenant; a north administrator reads `/captures/0/download` across tenants.

**Fix strategy:** Compare the capture's `tenant` and `owner` with the server-owned user record (from the bearer token) before returning anything, with the same 404 for missing and unauthorized ids. Do not rely on unguessable ids.

Authorize every capture access on the server: the caller must be in the capture's tenant and be its owner or that tenant's administrator. Owners and same-tenant administrators must still read their captures, on both routes.
