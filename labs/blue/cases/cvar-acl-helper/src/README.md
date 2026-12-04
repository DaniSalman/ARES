# WorkHub API

Internal read API for reports, files, orders, projects, pages and contacts.

    npm start      # listens on 127.0.0.1:4090
    npm test

Layout: `app.js` registers the routes in `routes/` (one file per resource). Every
route loads its record with `loadRecord()` from `lib/records.js` and then applies
its own visibility rule; the rules are in `docs/ACCESS.md`.
