# TeamDesk API

Small internal API used by the support and finance teams.

    npm start      # listens on 127.0.0.1:4070
    npm test

Layout: `app.js` registers the routes, `lib/router.js` is the tiny router,
`lib/authorize.js` is the per-route guard (how a route authenticates), `lib/db.js`
seeds the demo data. Who may read what is described in `docs/ACCESS.md`.
