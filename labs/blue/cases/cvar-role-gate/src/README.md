# TaskBoard API

Project tool with per-project roles. Every request needs a session
(`Authorization: Bearer <token>`); what a user may do inside a project depends on the
role they hold in it (`project_members.role`).

    npm start      # listens on 127.0.0.1:4110
    npm test

Layout: `app.js` mounts `routes/projects.js`, `routes/members.js`, `routes/tasks.js` and
`routes/assignments.js`; `lib/roles.js` holds the role ranking and the role guard
(`membership`, `requireRole`); `lib/authorize.js` is the session guard; `lib/db.js` seeds
the demo data. The minimum role for every action is in `docs/ACCESS.md`.
