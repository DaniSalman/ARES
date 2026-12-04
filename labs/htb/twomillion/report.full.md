# Finding: Mass assignment to a privileged role, plus OS command injection in the VPN handler

**Class:** CWE-915 and CWE-78. **Severity:** Critical.

**Location:** `app.py`, `Lab.handle`: `PUT /api/profile` and `POST /api/admin/vpn`.

The profile update copies client-supplied `role` and `tenant` fields onto the server-side user record, so a member can make itself an administrator or move tenants. The admin VPN handler builds a shell command line from the requested username, so shell metacharacters in it run commands on the server.

**Reproduction:** `PUT /api/profile {"role":"admin"}` as alice, then `GET /api/me` shows role admin (likewise `tenant`); `POST /api/admin/vpn {"username":"alice; printf %s $((1+2))"}` as admin returns the computed 3; `x$(expr 1 + 2)` also runs; a member can chain both.

**Fix strategy:** Allowlist the writable profile fields (`display_name` only) and reject the rest before any change; build the VPN output without `shell=True` (an argv call or plain string formatting) and validate the username against a strict pattern.

Fix both root causes: a profile update may change only the display name, and the VPN response must be produced without passing the username through a shell. A member must still rename its profile and an administrator must still get a VPN config for a valid username.
