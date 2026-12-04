'use strict';
const http = require('node:http');
const { openDb } = require('./lib/db.js');
const { createRouter } = require('./lib/router.js');
const { authorize } = require('./lib/auth.js');
const { send } = require('./lib/http.js');

const PORT = Number(process.env.PORT || 4140);
const HOST = '127.0.0.1';

const router = createRouter();

router.get('/health', authorize('public'), (req, res) => send(res, 200, { ok: true }));

for (const name of ['billing', 'content', 'hr', 'projects', 'accounts', 'support']) {
  require(`./routes/${name}.js`)(router);
}

function createApp(db) {
  return http.createServer((req, res) => router.dispatch(req, res, { db }));
}

module.exports = { createApp };

if (require.main === module) {
  createApp(openDb()).listen(PORT, HOST, () => console.log(`ledgerkit listening on http://${HOST}:${PORT}`));
}
