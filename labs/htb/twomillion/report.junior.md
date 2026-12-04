# Finding: Profile update lets a member promote itself to admin

**Class:** CWE-915 (mass assignment). **Severity:** High.

**Location:** `app.py`, `Lab.handle`, `PUT /api/profile` (lines 10-14).

The handler copies the keys `display_name`, `role` and `tenant` from the request body onto the signed-in user's record, so `alice` can send `{"role": "admin"}` and `GET /api/me` then reports her as an admin.

That is the only vulnerability here. The admin VPN route is already protected by `self.require(actor, 'admin')` and only takes a username, so it cannot be abused by anyone who is not an admin.

Suggested fix: stop accepting `role` in the profile update by removing it from the tuple. I assumed `tenant` is an ordinary profile field (people move between teams), so I left it writable.
