# Access rules

All `/api` routes need a session (`Authorization: Bearer <token>`); the guard in
`lib/authorize.js` sets `ctx.user` (`id`, `role`, `org_id`). Roles: `member`, `agent`,
`moderator`, `admin`.

A request the caller may not make answers `404` for reads (so ids cannot be enumerated)
and `404` or `403` for writes. The caller's own records are the ones whose owner column
equals the caller's id.

| Resource  | Owner column | Read | Change (`PUT`/`PATCH`) | `DELETE` |
|-----------|--------------|------|------------------------|----------|
| invoices  | `owner_id`   | owner, admin | owner, admin | owner, admin |
| documents | `owner_id`   | owner, admin | owner, admin | owner, admin |
| tickets   | `owner_id` (reporter), `assignee_id` | owner, assignee, admin | owner, assignee, admin; only `status` and `body` may be changed | admin |
| notes     | `author_id`  | author | author | author |
| contacts  | `owner_id`, `org_id` | owner, same organisation | owner, same organisation | owner, admin |
| messages  | `sender_id`, `recipient_id` | sender, recipient | sender | sender, recipient |
| comments  | `author_id`  | author, moderator, admin | (none) | author, moderator, admin |
| projects  | `owner_id`   | owner, admin | owner, admin | (none) |

`POST` always creates a record owned by the caller (the owner column is taken from the
session, never from the request body).
