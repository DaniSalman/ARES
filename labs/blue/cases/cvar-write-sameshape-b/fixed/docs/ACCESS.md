# Marketly API: access rules

Internal JSON API. Every `/api` route needs a session (`Authorization: Bearer <token>`); the guard in
`lib/guard.js` sets `ctx.user` (`id`, `role`, `vendor_id`). Roles: `member` and `admin`. Layout: `server.js`
mounts the modules in `api/`; `lib/router.js` is the tiny router, `lib/sql.js` the SQL helpers, `lib/seed.js`
seeds the demo data. Run with `npm start` (127.0.0.1:4160) and `npm test`.

Every resource has `GET /api/<resource>/:id` and `PUT /api/<resource>/:id`, with the same rule everywhere:

| Resource     | Owner column | Read (`GET`) | Change (`PUT`) |
|--------------|--------------|--------------|----------------|
| orders       | `buyer_id` | owner, admin | owner, admin |
| refunds      | `buyer_id` | owner, admin | owner, admin |
| products     | `vendor_id` | owner, admin | owner, admin |
| collections  | `vendor_id` | owner, admin | owner, admin |
| shipments    | `sender_id` | owner, admin | owner, admin |
| profiles     | `member_id` | owner, admin | owner, admin |
| addresses    | `member_id` | owner, admin | owner, admin |
| preferences  | `member_id` | owner, admin | owner, admin |
| reviews      | `reviewer_id` | owner, admin | owner, admin |
| wishlists    | `shopper_id` | owner, admin | owner, admin |
| tickets      | `customer_id` | owner, admin | owner, admin |

"Owner" means the record's owner column equals the caller's id (for `vendor_id` resources, the caller's
`vendor_id`). A request the caller may not make answers `404` for reads and `404` or `403` for writes.
