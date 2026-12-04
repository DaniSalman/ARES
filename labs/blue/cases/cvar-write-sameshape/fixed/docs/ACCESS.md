# LedgerKit API: access rules

Internal JSON API. Every `/api` route needs a session (`Authorization: Bearer <token>`); the guard in
`lib/auth.js` sets `ctx.user` (`id`, `role`, `account_id`). Roles: `member` and `admin`. Layout: `app.js`
mounts the modules in `routes/`; `lib/router.js` is the tiny router, `lib/store.js` the SQL helpers,
`lib/db.js` seeds the demo data. Run with `npm start` (127.0.0.1:4140) and `npm test`.

Every resource has `GET /api/<resource>/:id` and `PUT /api/<resource>/:id`, with the same rule everywhere:

| Resource   | Owner column  | Read (`GET`)  | Change (`PUT`) |
|------------|---------------|---------------|----------------|
| invoices   | `owner_id`    | owner, admin  | owner, admin |
| credits    | `owner_id`    | owner, admin  | owner, admin |
| articles   | `author_id`   | owner, admin  | owner, admin |
| drafts     | `author_id`   | owner, admin  | owner, admin |
| leaves     | `user_id`     | owner, admin  | owner, admin |
| expenses   | `user_id`     | owner, admin  | owner, admin |
| tasks      | `created_by`  | owner, admin  | owner, admin |
| milestones | `created_by`  | owner, admin  | owner, admin |
| wallets    | `account_id`  | owner, admin  | owner, admin |
| cards      | `account_id`  | owner, admin  | owner, admin |
| feedback   | `reporter_id` | owner, admin  | owner, admin |

"Owner" means the record's owner column equals the caller's id (for `account_id` resources, the caller's
`account_id`). A request the caller may not make answers `404` for reads and `404` or `403` for writes.
