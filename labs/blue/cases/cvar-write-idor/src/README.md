# DeskHub API

Internal JSON API for invoices, documents, tickets, notes, contacts, messages,
comments and projects.

    npm start      # listens on 127.0.0.1:4100
    npm test

Layout: `app.js` mounts one module per resource from `routes/`; `lib/router.js` is the
tiny router, `lib/authorize.js` the session guard, `lib/store.js` the SQL helpers
(`find`, `insert`, `update`, `deleteById`), `lib/db.js` seeds the demo data. Who may
read and change what is described in `docs/ACCESS.md`.

Every resource has `GET /api/<resource>/:id` and `POST /api/<resource>`; most also have a
`PUT`/`PATCH` and a `DELETE` on `/api/<resource>/:id`.
