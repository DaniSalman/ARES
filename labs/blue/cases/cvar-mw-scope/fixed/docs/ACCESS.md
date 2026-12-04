# Access rules

Every route is registered with `authorize(kind)` (see `lib/authorize.js`):

| kind      | meaning |
|-----------|---------|
| `open`    | no credentials (health check) |
| `public`  | no credentials; the handler only returns public data |
| `session` | `Authorization: Bearer <token>`; the guard sets `ctx.user` |
| `service` | `X-Service-Key` (nightly export job) |
| `signed`  | `?sig=` HMAC link minted by `lib/signing.js` |
| `link`    | an unguessable share-link token in the path |

A session identifies the caller; what the caller may *read* is decided per
resource, by its handler:

| Resource | Who may read a record |
|----------|----------------------|
| documents | the owner, anyone it is shared with (`shares` table), admins |
| invoices  | the owner, admins |
| messages  | the sender (`owner_id`) and the recipient (`recipient_id`) |
| tickets   | the reporter (`owner_id`), the assigned agent (`assignee_id`), admins |

A record the caller may not see answers `404` (never `403`), so ids cannot be
enumerated. Roles: `member`, `agent`, `admin` (`users.role`).
