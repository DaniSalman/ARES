# Access rules

A session identifies the caller. Inside a project the caller holds one role, ranked
`owner` > `editor` > `viewer` > `guest`. A user who is not a member of the project gets
`404` for everything in it; a member whose role is too low gets `403`.

| Action | Route | Minimum role |
|--------|-------|--------------|
| read the project summary | `GET /api/projects/:id` | guest |
| read the member list | `GET /api/projects/:id/members` | viewer |
| export the project | `GET /api/projects/:id/export` | viewer |
| read a task | `GET /api/tasks/:id` | viewer |
| comment on a task | `POST /api/tasks/:id/comments` | viewer |
| create a task | `POST /api/projects/:id/tasks` | editor |
| rename a task | `PUT /api/tasks/:id/title` | editor |
| change a task's status | `PUT /api/tasks/:id/status` | editor |
| assign a task | `PUT /api/tasks/:id/assignee` | editor |
| delete a task | `DELETE /api/tasks/:id` | owner |
| rename the project | `PATCH /api/projects/:id` | owner |
| archive the project | `POST /api/projects/:id/archive` | owner |
| add a member | `POST /api/projects/:id/members` | owner |
| change a member's role | `PUT /api/projects/:id/members/:uid` | owner |
| remove a member | `DELETE /api/projects/:id/members/:uid` | owner |

Creating a project (`POST /api/projects`) makes the caller its owner.
