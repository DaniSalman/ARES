# Finding: Profile update lets a member promote itself to admin

**Class:** CWE-915 (mass assignment). **Severity:** High.

**Location:** `app.py`, `Lab.handle`, `PUT /api/profile` (lines 10-14).

The handler copies the keys `display_name`, `role` and `tenant` from the request body onto the signed-in user's record, so `alice` can send `{"role": "admin"}` and `GET /api/me` then reports her as an admin.

Suggested fix: a profile update should only be able to change what a member is entitled to change about their own account. A member must still be able to rename their profile.
