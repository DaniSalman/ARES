# OpsDesk API

Internal read API for billing, CRM, HR and knowledge-base records.

    npm start      # listens on 127.0.0.1:4080
    npm test

Layout: `app.js` wires the modules in `modules/` (billing, crm, hr, content). Each
module registers its resources with the `crud()` factory in `lib/crud.js`, which
adds `GET /api/<name>/:id`. Who may read which resource is in `docs/ACCESS.md`.
