'use strict';
const http = require('node:http');
const { openDb } = require('./lib/db.js');
const { createRouter } = require('./lib/router.js');
const { authorize } = require('./lib/authorize.js');
const { send } = require('./lib/respond.js');

const PORT = Number(process.env.PORT || 4090);
const HOST = '127.0.0.1';

const router = createRouter();

router.get('/health', authorize('public'), (req, res) => send(res, 200, { ok: true }));

for (const name of ['reports', 'files', 'orders', 'projects', 'pages', 'contacts']) {
  require(`./routes/${name}.js`)(router);
}

function createApp(db) {
  return http.createServer((req, res) => router.dispatch(req, res, { db }));
}

module.exports = { createApp };

if (require.main === module) {
  createApp(openDb()).listen(PORT, HOST, () => console.log(`workhub listening on http://${HOST}:${PORT}`));
}
