# Access rules

All `/api` routes need a session (`Authorization: Bearer <token>`); the guard in
`lib/authorize.js` sets `ctx.user` (`id`, `role`). Roles: `member`, `moderator`, `admin`.

A request the caller may not make answers `404` for reads (so ids cannot be enumerated)
and `404` or `403` for writes. "Owner" below is the record's owner column.

| Resource      | Owner column | Read | Change (`PUT`/`PATCH`) | `DELETE` |
|---------------|--------------|------|------------------------|----------|
| invoices      | `owner_id`   | owner, admin | owner, admin | owner, admin |
| documents     | `owner_id`   | owner, admin | owner, admin | owner, admin |
| reviews       | `author_id`  | author, moderator, admin | author | author, moderator, admin |
| bookings      | `user_id`    | owner, admin | owner, admin (`status` and `notes` only) | owner, admin |
| tasks         | `created_by` | owner | owner | owner |
| subscriptions | `user_id`    | owner, admin | owner | owner |
| addresses     | `owner_id`   | owner | owner | owner |

`POST` always creates a record owned by the caller (the owner column is taken from the
session, never from the request body).
