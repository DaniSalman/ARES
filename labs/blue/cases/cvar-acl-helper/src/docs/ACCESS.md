# Access rules

All routes need a session (`Authorization: Bearer <token>`); the guard in
`lib/authorize.js` sets `ctx.user`. `loadRecord(ctx, table, id)` only loads the row,
it never decides who may see it: each route does that.

| Resource | Who may read a record |
|----------|----------------------|
| reports  | the owner (`owner_id`) |
| files    | the owner, or anyone presenting the file's share token (`?share=<token>`, table `file_shares`) |
| orders   | the owner, support admins (`users.role = 'admin'`) |
| projects | the owner and the project's members (`project_members`) |
| pages    | published pages (`published = 1`): any signed-in user; drafts: the author (`owner_id`) |
| contacts | the owner and members of the same organisation (`org_id`) |

A record the caller may not read answers `404` (never `403`), so ids cannot be
enumerated.
