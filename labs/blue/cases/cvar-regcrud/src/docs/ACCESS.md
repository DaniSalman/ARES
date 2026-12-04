# Access rules

`crud(router, name, options)` (lib/crud.js) registers `GET /api/<name>/:id`.
Options: `table`, `scope` (`owner`, `org`, `public`), `ownerField` (the column that
holds the owner's user id, default `owner_id`) and `canRead(row, user)` for rules
that do not fit a scope. Admins (`users.role = 'admin'`) can read every record that
needs a session.

| Resource | Who may read a record |
|----------|----------------------|
| invoices | the owner (`owner_id`) |
| payments | the member who recorded it (`created_by`) |
| quotes | the owner (`owner_id`) |
| contacts | members of the record's organisation (`org_id` = the caller's `org_id`) |
| deals | members of the record's organisation |
| notes | the author (`owner_id`) and anyone listed in `shared_with` (comma-separated user ids) |
| timesheets | the member it belongs to (`user_id`) |
| expenses | the member it belongs to (`account_id` is the member's user id) |
| leave_requests | the requester (`user_id`) |
| kb_articles | published articles (`published = 1`): any signed-in member; drafts: the author (`author_id`) |
| catalog | everyone, no session |
| announcements | everyone, no session; published rows only |

A record the caller may not read answers `404` (never `403`), so ids cannot be
enumerated.
